from zoneinfo import ZoneInfo

from sqlalchemy import delete, func, or_, select

from app.employees import Employee, store_draft
from app.planning import PlanningService
from app.schedule_rules import available, evaluate, stored_assignment
from app.workforce_auth import DomainError, as_utc, encode_password
from app.workforce_models import (
    ActivityLog, Availability, EmployeeInvitation, EmployeeRequest, LoginSession, ProposedChange, Schedule,
    ShiftAssignment, StaffingRequirement, User, utc_now,
)
from app.workforce_schemas import (
    ActivityView, AvailabilityInput, Dashboard, EmployeeProfile, EmployeeView, LeaveInput,
    RequestView, RestaurantSettings, StaffingInput, SwapInput, SwapOption,
)


class WorkforceService(PlanningService):
    def restaurant_settings(self) -> dict:
        restaurant = self.restaurant()
        return {"slug": restaurant.slug, **{field: getattr(restaurant, field) for field in RestaurantSettings.model_fields}}

    def planning_inputs(self) -> dict:
        employees = [record for record in self.employees() if record.status == "active"]
        absences = self.session.scalars(select(EmployeeRequest).where(
            EmployeeRequest.restaurant_id == self.tenant, EmployeeRequest.status == "approved",
            EmployeeRequest.kind.in_(("leave", "absence")),
        ))
        return {
            "restaurant": self.restaurant_settings(),
            "staffing": self.staffing(),
            "employees": [
                {**record.model_dump(mode="json"), "availability": [
                    rule.model_dump(mode="json") for rule in self.availability(record.id)
                ]}
                for record in employees
            ],
            "approved_absences": [RequestView.model_validate(item).model_dump(mode="json") for item in absences],
        }

    def update_restaurant(self, data: RestaurantSettings) -> dict:
        self.actor.manager()
        restaurant = self.restaurant(lock=True)
        if restaurant.timezone_name != data.timezone_name or restaurant.currency != data.currency:
            if self.session.scalar(select(Schedule.id).where(Schedule.restaurant_id == self.tenant).limit(1)):
                raise DomainError("Timezone and currency are fixed once a schedule exists.")
        for field, value in data.model_dump().items():
            setattr(restaurant, field, value)
        self.audit("update", "restaurant", self.tenant)
        return self.restaurant_settings()

    def employees(self) -> list[EmployeeView]:
        self.actor.manager()
        rows = self.session.scalars(select(Employee).where(Employee.restaurant_id == self.tenant).order_by(Employee.id))
        return [EmployeeView.model_validate(row) for row in rows]

    def employee_view(self, employee_id: int) -> EmployeeView:
        if self.actor.role != "manager" and self.actor.employee_id != employee_id:
            raise DomainError("Employee not found.", 404)
        return EmployeeView.model_validate(self.employee(employee_id))

    def ensure_unique_email(self, email: str, employee_id: int | None = None) -> None:
        if self.session.scalar(select(Employee.id).where(
            Employee.restaurant_id == self.tenant, Employee.email == email, Employee.id != employee_id,
        )) is not None:
            raise DomainError("This employee email already exists.")
        if self.session.scalar(select(User.id).where(
            User.restaurant_id == self.tenant, User.email == email,
            or_(User.employee_id.is_(None), User.employee_id != employee_id),
        )) is not None:
            raise DomainError("This email already belongs to an account.")

    def create_employee(self, data: EmployeeProfile) -> EmployeeView:
        self.actor.manager()
        self.restaurant(lock=True)
        self.ensure_unique_email(data.email)
        employee = store_draft(
            self.session, self.tenant, data,
            hourly_wage_minor=data.hourly_wage_minor, max_weekly_hours=data.max_weekly_hours,
        )
        self.audit("create_draft", "employee", employee.id)
        return EmployeeView.model_validate(employee)

    def update_employee(self, employee_id: int, data: EmployeeProfile) -> EmployeeView:
        self.actor.manager()
        self.restaurant(lock=True)
        employee = self.employee(employee_id)
        self.ensure_unique_email(data.email, employee_id)
        if employee.email != data.email:
            self.session.execute(delete(EmployeeInvitation).where(EmployeeInvitation.employee_id == employee_id))
        for field, value in data.model_dump(mode="json").items():
            setattr(employee, field, value)
        account = self.session.scalar(select(User).where(User.employee_id == employee_id, User.restaurant_id == self.tenant))
        if account:
            account.email = data.email
        self.audit("update", "employee", employee.id)
        return EmployeeView.model_validate(employee)

    def activate_employee(self, employee_id: int) -> EmployeeView:
        self.actor.manager()
        self.restaurant(lock=True)
        employee = self.employee(employee_id)
        if employee.status != "draft":
            raise DomainError("Only a draft employee can be approved.")
        employee.status = "active"
        self.audit("approve", "employee", employee_id)
        return EmployeeView.model_validate(employee)

    def set_employee_password(self, employee_id: int, password: str) -> None:
        self.actor.manager()
        self.restaurant(lock=True)
        employee = self.employee(employee_id)
        if employee.status != "active":
            raise DomainError("Approve the employee before provisioning an account.")
        self.ensure_unique_email(employee.email, employee_id)
        encoded = encode_password(password)
        user = self.session.scalar(select(User).where(User.restaurant_id == self.tenant, User.employee_id == employee_id))
        if user is None:
            self.session.add(User(
                restaurant_id=self.tenant, employee_id=employee_id, email=employee.email,
                role="employee", password_hash=encoded,
            ))
        else:
            user.password_hash = encoded
            self.session.execute(delete(LoginSession).where(LoginSession.user_id == user.id))
        self.audit("set_password", "employee", employee_id)

    def deactivate_employee(self, employee_id: int) -> None:
        self.actor.manager()
        self.restaurant(lock=True)
        employee = self.employee(employee_id)
        employee.status = "inactive"
        employee.portal_token_digest = None
        self.session.execute(delete(EmployeeInvitation).where(EmployeeInvitation.employee_id == employee_id))
        users = select(User.id).where(User.restaurant_id == self.tenant, User.employee_id == employee_id)
        self.session.execute(delete(LoginSession).where(LoginSession.user_id.in_(users)))
        self.audit("deactivate", "employee", employee_id)

    def availability(self, employee_id: int) -> list[AvailabilityInput]:
        if self.actor.role != "manager" and self.actor.employee_id != employee_id:
            raise DomainError("Employee not found.", 404)
        self.employee(employee_id)
        rows = self.session.scalars(select(Availability).where(
            Availability.restaurant_id == self.tenant, Availability.employee_id == employee_id,
        ).order_by(Availability.id))
        return [AvailabilityInput(weekday=row.weekday, specific_date=row.specific_date, windows=row.windows) for row in rows]

    def write_availability(self, employee_id: int, data: AvailabilityInput) -> AvailabilityInput:
        self.employee(employee_id)
        self.session.execute(delete(Availability).where(
            Availability.restaurant_id == self.tenant, Availability.employee_id == employee_id,
            Availability.weekday == data.weekday, Availability.specific_date == data.specific_date,
        ))
        self.session.add(Availability(
            restaurant_id=self.tenant, employee_id=employee_id, weekday=data.weekday,
            specific_date=data.specific_date, windows=[window.model_dump(mode="json") for window in data.windows],
        ))
        self.audit("replace_availability", "employee", employee_id)
        return data

    def set_availability(self, employee_id: int, data: AvailabilityInput) -> AvailabilityInput:
        self.actor.manager()
        self.restaurant(lock=True)
        return self.write_availability(employee_id, data)

    def stage_availability(self, employee_id: int, data: AvailabilityInput) -> AvailabilityInput | RequestView:
        self.actor.manager()
        self.restaurant(lock=True)
        employee = self.employee(employee_id)
        if employee.status == "draft":
            return self.write_availability(employee_id, data)
        if employee.status != "active":
            raise DomainError("Availability can only be entered for draft or active employees.", 422)
        payload = data.model_dump(mode="json")
        pending = self.session.scalars(self.request_query().where(
            EmployeeRequest.kind == "availability", EmployeeRequest.status == "pending",
            EmployeeRequest.employee_id == employee_id,
        ))
        for request in pending:
            if request.payload == payload:
                return RequestView.model_validate(request)
        request = EmployeeRequest(
            restaurant_id=self.tenant, employee_id=employee_id, kind="availability",
            payload=payload, note="Proposed through MCP for manager review.",
        )
        self.session.add(request)
        self.session.flush()
        self.audit("submit", "request", request.id)
        return RequestView.model_validate(request)

    def staffing(self) -> list[dict]:
        self.actor.manager()
        rows = self.session.scalars(select(StaffingRequirement).where(
            StaffingRequirement.restaurant_id == self.tenant,
        ).order_by(StaffingRequirement.id))
        return [{"id": row.id, **{field: getattr(row, field) for field in StaffingInput.model_fields}} for row in rows]

    def create_staffing(self, data: StaffingInput) -> dict:
        self.actor.manager()
        self.restaurant(lock=True)
        requirement = StaffingRequirement(restaurant_id=self.tenant, **data.model_dump())
        self.session.add(requirement)
        self.session.flush()
        self.audit("create", "staffing_requirement", requirement.id)
        return {"id": requirement.id, **data.model_dump()}

    def delete_staffing(self, requirement_id: int) -> None:
        self.actor.manager()
        self.restaurant(lock=True)
        requirement = self.session.scalar(select(StaffingRequirement).where(
            StaffingRequirement.restaurant_id == self.tenant, StaffingRequirement.id == requirement_id,
        ))
        if requirement is None:
            raise DomainError("Staffing requirement not found.", 404)
        self.session.delete(requirement)
        self.audit("delete", "staffing_requirement", requirement_id)

    def employee_actor(self) -> int:
        if self.actor.role != "employee" or self.actor.employee_id is None:
            raise DomainError("Employee role required.", 403)
        return self.actor.employee_id

    def add_request(self, kind: str, **fields) -> RequestView:
        employee_id = self.employee_actor()
        request = EmployeeRequest(restaurant_id=self.tenant, employee_id=employee_id, kind=kind, **fields)
        self.session.add(request)
        self.session.flush()
        self.audit("submit", "request", request.id)
        return RequestView.model_validate(request)

    def request_leave(self, data: LeaveInput) -> RequestView:
        self.restaurant(lock=True)
        return self.add_request(data.kind, starts_at=data.starts_at, ends_at=data.ends_at, note=data.note)

    def request_availability(self, data: AvailabilityInput) -> RequestView:
        self.restaurant(lock=True)
        return self.add_request("availability", payload=data.model_dump(mode="json"))

    def swap_shifts(self, first_id: int, second_id: int):
        rows = self.session.execute(
            select(ShiftAssignment, Schedule).join(Schedule, Schedule.id == ShiftAssignment.schedule_id).where(
                ShiftAssignment.id.in_([first_id, second_id]), ShiftAssignment.restaurant_id == self.tenant,
                Schedule.restaurant_id == self.tenant, Schedule.status == "published",
            )
        ).all()
        by_id = {shift.id: (shift, schedule) for shift, schedule in rows}
        if len(by_id) != 2:
            raise DomainError("Published assignments not found.", 404)
        return by_id[first_id], by_id[second_id]

    def request_swap(self, data: SwapInput) -> RequestView:
        employee_id = self.employee_actor()
        self.restaurant(lock=True)
        first, second = self.swap_shifts(data.own_assignment_id, data.colleague_assignment_id)
        own, own_schedule = first
        other, other_schedule = second
        if own.employee_id != employee_id or other.employee_id == employee_id:
            raise DomainError("A swap needs your own assignment and a colleague's assignment.", 403)
        return self.add_request("swap", note=data.note, payload={
            "own_assignment_id": own.id, "colleague_assignment_id": other.id, "peer_id": other.employee_id,
            "own_version": own_schedule.version, "peer_version": other_schedule.version, "peer_consented": False,
        })

    def swap_options(self, schedule_id: int, assignment_id: int) -> list[SwapOption]:
        employee_id = self.employee_actor()
        self.schedule(schedule_id)
        own = next((row for row in self.shift_rows(schedule_id) if row.id == assignment_id), None)
        if own is None:
            raise DomainError("Assignment not found.", 404)
        rows = self.session.scalars(
            select(ShiftAssignment).join(Employee, Employee.id == ShiftAssignment.employee_id).where(
                ShiftAssignment.restaurant_id == self.tenant, ShiftAssignment.schedule_id == schedule_id,
                ShiftAssignment.employee_id != employee_id, ShiftAssignment.required_role == own.required_role,
                Employee.status == "active",
            ).order_by(ShiftAssignment.starts_at, ShiftAssignment.id)
        )
        return [
            SwapOption(
                assignment_id=row.id, required_role=row.required_role,
                starts_at=as_utc(row.starts_at), ends_at=as_utc(row.ends_at),
            )
            for row in rows
        ]

    def request_query(self):
        query = select(EmployeeRequest).where(EmployeeRequest.restaurant_id == self.tenant)
        if self.actor.role == "employee":
            query = query.where(or_(
                EmployeeRequest.employee_id == self.actor.employee_id,
                (EmployeeRequest.kind == "swap") & (EmployeeRequest.payload["peer_id"].as_integer() == self.actor.employee_id),
            ))
        return query

    def requests(self) -> list[RequestView]:
        return [RequestView.model_validate(row) for row in self.session.scalars(self.request_query().order_by(EmployeeRequest.id.desc()))]

    def pending_request(self, request_id: int) -> EmployeeRequest:
        request = self.session.scalar(self.request_query().where(EmployeeRequest.id == request_id))
        if request is None:
            raise DomainError("Request not found.", 404)
        if request.status != "pending":
            raise DomainError("Request has already been decided.")
        return request

    def consent_swap(self, request_id: int, approve: bool) -> RequestView:
        employee_id = self.employee_actor()
        self.restaurant(lock=True)
        request = self.pending_request(request_id)
        if request.kind != "swap" or request.payload["peer_id"] != employee_id:
            raise DomainError("Only the named colleague can consent to this swap.", 403)
        if approve:
            request.payload = {**request.payload, "peer_consented": True}
        else:
            request.status = "rejected"
            request.decided_at = utc_now()
        self.audit("consent", "request", request.id, "accepted" if approve else "rejected")
        return RequestView.model_validate(request)

    def swap_plan(self, request: EmployeeRequest):
        data = request.payload
        if not data["peer_consented"]:
            raise DomainError("The colleague must consent before approval.")
        first, second = self.swap_shifts(data["own_assignment_id"], data["colleague_assignment_id"])
        own, own_schedule = first
        peer, peer_schedule = second
        self.check_version(own_schedule, data["own_version"])
        self.check_version(peer_schedule, data["peer_version"])
        if own.employee_id != request.employee_id or peer.employee_id != data["peer_id"]:
            raise DomainError("The assignments have changed.")
        changes = {own.id: peer.employee_id, peer.id: own.employee_id}
        schedules = {entry.id: entry for entry in (own_schedule, peer_schedule)}
        rows = {entry.id: self.shift_rows(entry.id) for entry in schedules.values()}
        candidates = {
            key: [stored_assignment(row, employee_id=changes.get(row.id)) for row in shifts]
            for key, shifts in rows.items()
        }
        weeks = {key: entry.week_start for key, entry in schedules.items()}
        restaurant = self.restaurant()
        rates = {
            (key, index): row.wage_minor for key, shifts in rows.items()
            for index, row in enumerate(shifts) if row.id not in changes
        }
        shift_ids = {key: [row.id for row in shifts] for key, shifts in rows.items()}
        reports = [evaluate(self.session, restaurant, week, candidates, weeks, saved_rates=rates, shift_ids=shift_ids)
                   for week in sorted(set(weeks.values()))]
        return schedules, rows, changes, reports

    def apply_swap(self, request: EmployeeRequest) -> None:
        schedules, rows, changes, reports = self.swap_plan(request)
        for report in reports:
            self.require_valid(report, coverage=True)
        for schedule in schedules.values():
            self.apply(schedule, rows[schedule.id], changes)

    def inspect_swap(self, request_id: int):
        self.actor.manager()
        request = self.pending_request(request_id)
        if request.kind != "swap":
            raise DomainError("Request is not a shift swap.", 422)
        schedules, _, changes, reports = self.swap_plan(request)
        return request, {key: schedule.version for key, schedule in schedules.items()}, changes, reports

    def recommend_swap(self, request_id: int, note: str) -> RequestView:
        self.actor.manager()
        self.restaurant(lock=True)
        request, versions, _, reports = self.inspect_swap(request_id)
        for report in reports:
            self.require_valid(report, coverage=True)
        proposal = {"note": note, "versions": {str(key): value for key, value in versions.items()}}
        if request.payload.get("mcp_recommendation") != proposal:
            request.payload = {**request.payload, "mcp_recommendation": proposal}
            self.audit("recommend_swap", "request", request.id)
        return RequestView.model_validate(request)

    def affected_shifts(self, request: EmployeeRequest) -> list[ShiftAssignment]:
        if request.kind not in {"leave", "absence", "availability"} or request.status == "rejected":
            return []
        query = select(ShiftAssignment).join(
            Schedule, Schedule.id == ShiftAssignment.schedule_id,
        ).where(
            ShiftAssignment.restaurant_id == self.tenant, ShiftAssignment.employee_id == request.employee_id,
            Schedule.restaurant_id == self.tenant, Schedule.status == "published",
        ).order_by(ShiftAssignment.starts_at, ShiftAssignment.id)
        if request.kind != "availability":
            return list(self.session.scalars(query.where(
                ShiftAssignment.starts_at < request.ends_at, ShiftAssignment.ends_at > request.starts_at,
            )))
        if request.status == "approved":
            return list(self.session.scalars(query.where(
                ShiftAssignment.id.in_(request.payload.get("affected_assignment_ids", [])),
            )))
        proposed = AvailabilityInput.model_validate(request.payload)
        current = self.availability(request.employee_id)
        updated = [
            rule for rule in current
            if (rule.weekday, rule.specific_date) != (proposed.weekday, proposed.specific_date)
        ] + [proposed]
        zone = ZoneInfo(self.restaurant().timezone_name)
        return [
            row for row in self.session.scalars(query.where(ShiftAssignment.ends_at > utc_now()))
            if available(stored_assignment(row), current, zone)
            and not available(stored_assignment(row), updated, zone)
        ]

    def decide_request(self, request_id: int, approve: bool) -> RequestView:
        self.actor.manager()
        if self.actor.source != "rest":
            raise DomainError("Only the manager API can decide requests.", 403)
        self.restaurant(lock=True)
        request = self.pending_request(request_id)
        if approve and request.kind == "swap":
            self.apply_swap(request)
        if approve and request.kind == "availability":
            affected = [row.id for row in self.affected_shifts(request)]
            self.write_availability(request.employee_id, AvailabilityInput.model_validate(request.payload))
            request.payload = {**request.payload, "affected_assignment_ids": affected}
        if approve and request.kind in {"leave", "absence"}:
            affected = [row.id for row in self.affected_shifts(request)]
            request.payload = {**request.payload, "affected_assignment_ids": sorted(affected)}
        request.status = "approved" if approve else "rejected"
        request.decided_at = utc_now()
        self.audit("decide", "request", request.id, request.status)
        return RequestView.model_validate(request)

    def dashboard(self) -> Dashboard:
        self.actor.manager()
        counts = {}
        for label, model, field, value in (
            ("active_employees", Employee, Employee.status, "active"),
            ("pending_requests", EmployeeRequest, EmployeeRequest.status, "pending"),
            ("pending_proposals", ProposedChange, ProposedChange.status, "pending"),
            ("draft_schedules", Schedule, Schedule.status, "draft"),
            ("published_schedules", Schedule, Schedule.status, "published"),
        ):
            counts[label] = self.session.scalar(select(func.count()).select_from(model).where(
                model.restaurant_id == self.tenant, field == value,
            ))
        return Dashboard(**counts)

    def activity(self, limit: int) -> list[ActivityView]:
        self.actor.manager()
        rows = self.session.scalars(select(ActivityLog).where(ActivityLog.restaurant_id == self.tenant)
                                   .order_by(ActivityLog.id.desc()).limit(limit))
        return [ActivityView.model_validate(row) for row in rows]
