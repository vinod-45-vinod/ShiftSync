from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.employees import Employee
from app.schedule_rules import evaluate, stored_assignment
from app.workforce_auth import Actor, DomainError, as_utc
from app.workforce_models import ActivityLog, ProposedChange, Restaurant, Schedule, ShiftAssignment, utc_now
from app.workforce_schemas import (
    AssignmentView, Candidate, CostPreview, Draft, DraftEdit, ProposalInput,
    ProposalView, Replacement, ScheduleView, ValidationReport,
)


class PlanningService:
    def __init__(self, session: Session, actor: Actor):
        self.session = session
        self.actor = actor
        self.tenant = actor.restaurant_id

    def restaurant(self, *, lock: bool = False) -> Restaurant:
        restaurant = self.session.get(Restaurant, self.tenant, with_for_update=lock, populate_existing=lock)
        if restaurant is None:
            raise DomainError("Restaurant not found.", 404)
        if lock and self.actor.role == "employee" and self.employee(self.actor.employee_id).status != "active":
            raise DomainError("Active employee account required.", 403)
        return restaurant

    def audit(self, operation: str, entity: str, entity_id: int | None, result: str = "success") -> None:
        self.session.add(ActivityLog(
            restaurant_id=self.tenant, actor=self.actor.label, source=self.actor.source,
            operation=operation, entity=entity, entity_id=entity_id, result=result,
        ))

    def employee(self, employee_id: int) -> Employee:
        employee = self.session.scalar(select(Employee).where(
            Employee.restaurant_id == self.tenant, Employee.id == employee_id,
        ))
        if employee is None:
            raise DomainError("Employee not found.", 404)
        return employee

    def schedule_query(self):
        query = select(Schedule).where(Schedule.restaurant_id == self.tenant)
        if self.actor.role == "employee":
            own_schedules = select(ShiftAssignment.schedule_id).where(
                ShiftAssignment.restaurant_id == self.tenant, ShiftAssignment.employee_id == self.actor.employee_id,
            )
            query = query.where(Schedule.status == "published", Schedule.id.in_(own_schedules))
        return query

    def schedule(self, schedule_id: int) -> Schedule:
        schedule = self.session.scalar(self.schedule_query().where(Schedule.id == schedule_id))
        if schedule is None:
            raise DomainError("Schedule not found.", 404)
        return schedule

    def shift_rows(self, schedule_id: int) -> list[ShiftAssignment]:
        query = select(ShiftAssignment).where(
            ShiftAssignment.restaurant_id == self.tenant, ShiftAssignment.schedule_id == schedule_id,
        )
        if self.actor.role == "employee":
            query = query.where(ShiftAssignment.employee_id == self.actor.employee_id)
        return list(self.session.scalars(query.order_by(ShiftAssignment.starts_at, ShiftAssignment.id)))

    def schedule_view(self, schedule: Schedule) -> ScheduleView:
        return ScheduleView(
            id=schedule.id, week_start=schedule.week_start, status=schedule.status, version=schedule.version,
            created_at=as_utc(schedule.created_at), updated_at=as_utc(schedule.updated_at),
            published_at=as_utc(schedule.published_at) if schedule.published_at else None,
            assignments=[
                AssignmentView(
                    **stored_assignment(shift).model_dump(), id=shift.id,
                    wage_minor=shift.wage_minor if self.actor.role == "manager" else None,
                )
                for shift in self.shift_rows(schedule.id)
            ],
        )

    def list_schedules(self) -> list[ScheduleView]:
        schedules = self.session.scalars(self.schedule_query().order_by(Schedule.week_start.desc()))
        return [self.schedule_view(schedule) for schedule in schedules]

    @staticmethod
    def check_version(schedule: Schedule, version: int) -> None:
        if schedule.version != version:
            raise DomainError("Schedule changed. Reload the current version.")

    @staticmethod
    def require_valid(report: ValidationReport, *, coverage: bool) -> None:
        issues = [issue for issue in report.issues if coverage or issue.code != "coverage"]
        if issues:
            raise DomainError({"message": "Schedule validation failed.", "issues": [
                issue.model_dump(mode="json") for issue in issues
            ]}, 422)

    def replace_draft_assignments(self, schedule: Schedule, assignments) -> None:
        self.session.execute(delete(ShiftAssignment).where(
            ShiftAssignment.restaurant_id == self.tenant, ShiftAssignment.schedule_id == schedule.id,
        ))
        wages = dict(self.session.execute(select(Employee.id, Employee.hourly_wage_minor).where(
            Employee.restaurant_id == self.tenant,
            Employee.id.in_({entry.employee_id for entry in assignments}),
        )).all())
        self.session.add_all([
            ShiftAssignment(
                **entry.model_dump(mode="python"), restaurant_id=self.tenant,
                schedule_id=schedule.id, wage_minor=wages[entry.employee_id],
            )
            for entry in assignments
        ])
        self.session.flush()

    def create_schedule(self, data: Draft, *, require_coverage: bool = False) -> ScheduleView:
        self.actor.manager()
        restaurant = self.restaurant(lock=True)
        if self.session.scalar(self.schedule_query().where(Schedule.week_start == data.week_start)) is not None:
            raise DomainError("A schedule already exists for this week.")
        report = evaluate(self.session, restaurant, data.week_start, {-1: data.assignments}, {-1: data.week_start})
        self.require_valid(report, coverage=require_coverage)
        schedule = Schedule(restaurant_id=self.tenant, week_start=data.week_start)
        self.session.add(schedule)
        self.session.flush()
        self.replace_draft_assignments(schedule, data.assignments)
        self.audit("create_draft", "schedule", schedule.id)
        return self.schedule_view(schedule)

    def edit_schedule(self, schedule_id: int, data: DraftEdit) -> ScheduleView:
        self.actor.manager()
        restaurant = self.restaurant(lock=True)
        schedule = self.schedule(schedule_id)
        self.check_version(schedule, data.version)
        if schedule.status != "draft":
            raise DomainError("Published schedules require an approved change.")
        report = evaluate(
            self.session, restaurant, schedule.week_start,
            {schedule.id: data.assignments}, {schedule.id: schedule.week_start},
        )
        self.require_valid(report, coverage=False)
        self.replace_draft_assignments(schedule, data.assignments)
        schedule.version += 1
        schedule.updated_at = utc_now()
        self.audit("edit_draft", "schedule", schedule.id)
        return self.schedule_view(schedule)

    def validate(self, schedule_id: int) -> ValidationReport:
        self.actor.manager()
        schedule = self.schedule(schedule_id)
        return self.review(schedule, self.shift_rows(schedule_id))

    def validate_draft(self, data: Draft, schedule_id: int | None = None, version: int | None = None) -> ValidationReport:
        self.actor.manager()
        if schedule_id is not None:
            schedule = self.schedule(schedule_id)
            self.check_version(schedule, version)
            if schedule.status != "draft" or schedule.week_start != data.week_start:
                raise DomainError("The draft must match the selected unpublished week.", 422)
        key = schedule_id or -1
        return evaluate(self.session, self.restaurant(), data.week_start,
                        {key: data.assignments}, {key: data.week_start})

    def review(self, schedule: Schedule, rows: list[ShiftAssignment], changes: dict[int, int] | None = None):
        changes = changes or {}
        assignments = [stored_assignment(row, employee_id=changes.get(row.id)) for row in rows]
        rates = {
            (schedule.id, index): row.wage_minor for index, row in enumerate(rows)
            if schedule.status == "published" and row.id not in changes
        }
        return evaluate(
            self.session, self.restaurant(), schedule.week_start,
            {schedule.id: assignments}, {schedule.id: schedule.week_start},
            saved_rates=rates,
            shift_ids={schedule.id: [row.id for row in rows]},
        )

    def publish(self, schedule_id: int, version: int) -> ScheduleView:
        self.actor.manager()
        if self.actor.source != "rest":
            raise DomainError("Only the manager API can publish a schedule.", 403)
        self.restaurant(lock=True)
        schedule = self.schedule(schedule_id)
        self.check_version(schedule, version)
        if schedule.status != "draft":
            raise DomainError("Only draft schedules can be published.")
        rows = self.shift_rows(schedule_id)
        self.require_valid(self.review(schedule, rows), coverage=True)
        for row in rows:
            row.wage_minor = self.employee(row.employee_id).hourly_wage_minor
        schedule.status = "published"
        schedule.version += 1
        schedule.published_at = schedule.updated_at = utc_now()
        self.audit("publish", "schedule", schedule_id)
        return self.schedule_view(schedule)

    @staticmethod
    def resolve_changes(rows: list[ShiftAssignment], changes: list[Replacement]) -> dict[int, int]:
        originals = {row.id: row.employee_id for row in rows}
        result = {change.assignment_id: change.employee_id for change in changes}
        if not result.keys() <= originals.keys():
            raise DomainError("Assignment not found in this schedule.", 404)
        if any(originals[assignment_id] == employee_id for assignment_id, employee_id in result.items()):
            raise DomainError("Each change must assign a different employee.", 422)
        return result

    def preview(self, schedule_id: int, data: ProposalInput) -> CostPreview:
        self.actor.manager()
        schedule = self.schedule(schedule_id)
        self.check_version(schedule, data.version)
        rows = self.shift_rows(schedule_id)
        changes = self.resolve_changes(rows, data.changes)
        current = self.review(schedule, rows)
        projected = self.review(schedule, rows, changes)
        return CostPreview(
            current_cost_minor=current.labor.cost_minor, projected_cost_minor=projected.labor.cost_minor,
            savings_minor=current.labor.cost_minor - projected.labor.cost_minor, validation=projected,
        )

    def candidates(self, schedule_id: int, assignment_id: int) -> list[Candidate]:
        self.actor.manager()
        schedule = self.schedule(schedule_id)
        rows = self.shift_rows(schedule_id)
        vacant = next((row for row in rows if row.id == assignment_id), None)
        if vacant is None:
            raise DomainError("Assignment not found in this schedule.", 404)
        current = self.review(schedule, rows).labor.cost_minor
        candidates = []
        for employee in self.session.scalars(select(Employee).where(
            Employee.restaurant_id == self.tenant, Employee.role == vacant.required_role,
            Employee.status == "active", Employee.id != vacant.employee_id,
        )):
            report = self.review(schedule, rows, {assignment_id: employee.id})
            if any(issue.code != "coverage" or schedule.status == "published" for issue in report.issues):
                continue
            candidates.append(Candidate(
                employee_id=employee.id, name=employee.name, hourly_wage_minor=employee.hourly_wage_minor,
                projected_cost_minor=report.labor.cost_minor, savings_minor=current - report.labor.cost_minor,
                role=employee.role, available=True,
                resulting_weekly_minutes=[entry for entry in report.weekly_minutes if entry.employee_id == employee.id],
            ))
        return sorted(candidates, key=lambda candidate: (candidate.projected_cost_minor, candidate.employee_id))

    def propose(self, schedule_id: int, data: ProposalInput) -> ProposalView:
        self.actor.manager()
        self.restaurant(lock=True)
        schedule = self.schedule(schedule_id)
        preview = self.preview(schedule_id, data)
        self.require_valid(preview.validation, coverage=schedule.status == "published")
        proposal = ProposedChange(
            restaurant_id=self.tenant, schedule_id=schedule_id, base_version=data.version,
            changes=[change.model_dump(mode="json") for change in data.changes],
        )
        self.session.add(proposal)
        self.session.flush()
        self.audit("propose_change", "proposal", proposal.id)
        return ProposalView.model_validate(proposal)

    def proposals(self, schedule_id: int) -> list[ProposalView]:
        self.actor.manager()
        self.schedule(schedule_id)
        rows = self.session.scalars(select(ProposedChange).where(
            ProposedChange.restaurant_id == self.tenant, ProposedChange.schedule_id == schedule_id,
        ).order_by(ProposedChange.id.desc()))
        return [ProposalView.model_validate(row) for row in rows]

    def decide_proposal(self, proposal_id: int, approve: bool) -> ProposalView:
        self.actor.manager()
        if self.actor.source != "rest":
            raise DomainError("Only the manager API can decide proposals.", 403)
        self.restaurant(lock=True)
        proposal = self.session.scalar(select(ProposedChange).where(
            ProposedChange.id == proposal_id, ProposedChange.restaurant_id == self.tenant,
        ))
        if proposal is None:
            raise DomainError("Proposal not found.", 404)
        if proposal.status != "pending":
            raise DomainError("Proposal has already been decided.")
        if approve:
            schedule = self.schedule(proposal.schedule_id)
            self.check_version(schedule, proposal.base_version)
            rows = self.shift_rows(schedule.id)
            changes = self.resolve_changes(rows, [Replacement.model_validate(change) for change in proposal.changes])
            self.require_valid(self.review(schedule, rows, changes), coverage=schedule.status == "published")
            self.apply(schedule, rows, changes)
        proposal.status = "approved" if approve else "rejected"
        proposal.decided_at = utc_now()
        self.audit("decide_change", "proposal", proposal.id, proposal.status)
        return ProposalView.model_validate(proposal)

    def apply(self, schedule: Schedule, rows: list[ShiftAssignment], changes: dict[int, int]) -> None:
        for row in rows:
            if row.id in changes:
                employee = self.employee(changes[row.id])
                row.employee_id = employee.id
                row.wage_minor = employee.hourly_wage_minor
        schedule.version += 1
        schedule.updated_at = utc_now()
