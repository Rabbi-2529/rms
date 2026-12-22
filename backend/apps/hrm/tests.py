"""HRM & payroll tests. Exit criterion of Phase 5: a monthly payroll computed from attendance
posts balanced entries to Accounts."""
import datetime
from decimal import Decimal as D

from apps.accounts.chart import ensure_chart
from apps.accounts.models import Account, JournalEntry, JournalLine
from apps.core.testing import PASSWORD
from apps.inventory.tests import InventoryBase
from apps.payroll.models import PayrollRun
from apps.users.models import User

from . import services
from .models import Attendance, AttendancePoint, Employee, HrSettings, ShiftPattern

MARCH = [datetime.date(2025, 3, d) for d in range(1, 32)]


def day(n):
    return datetime.date(2025, 3, n)


class HrmBase(InventoryBase):
    def setUp(self):
        super().setUp()
        self.hr = User(username="hr1", role="hr", restaurant=self.restaurant, branch=None)
        self.hr.set_password(PASSWORD)
        self.hr.save()
        self.tz = services.tz_of(self.restaurant)
        self.morning = ShiftPattern.objects.create(restaurant=self.restaurant, name="Morning",
                                                   start_time=datetime.time(9), end_time=datetime.time(17),
                                                   break_minutes=60, grace_minutes=10)

    def employee(self, first, branch=None, user=None, **kw):
        data = {"first_name": first, "joining_date": "2025-01-01", "branch": (branch or self.branch).id,
                "user": user.id if user else None, **kw}
        return Employee.objects.get(pk=self.ok(self.api("post", "/hrm/employees/", data, user=self.hr), 201)["id"])

    def at(self, d, hh, mm=0):
        return datetime.datetime.combine(d, datetime.time(hh, mm), tzinfo=self.tz)

    def attend(self, emp, d, start=(9, 0), end=(17, 0)):
        return services.save_manual(emp, d, self.at(d, *start), self.at(d, *end), "", self.hr)

    def acc(self, key):
        ensure_chart(self.restaurant)
        return Account.objects.get(restaurant=self.restaurant, system_key=key)

    def bal(self, key):
        acc = self.acc(key)
        lines = JournalLine.objects.filter(account=acc)
        dr = sum((x.debit for x in lines), D("0"))
        cr = sum((x.credit for x in lines), D("0"))
        return dr - cr if acc.debit_normal else cr - dr


class PayrollExitCriteriaTests(HrmBase):
    """March 2025: A works at the main branch (Fridays off, Morning shift); B joins branch 2 on the 17th."""

    def setUp(self):
        super().setUp()
        self.ok(self.api("post", "/hrm/holidays/", {"date": "2025-03-26", "name": "Independence Day"}, user=self.hr), 201)
        self.annual = self.ok(self.api("post", "/hrm/leave-types/", {"name": "Annual", "days_per_year": "10"},
                                       user=self.hr), 201)["id"]
        self.unpaid = self.ok(self.api("post", "/hrm/leave-types/", {"name": "Unpaid", "is_paid": False},
                                       user=self.hr), 201)["id"]
        self.a = self.employee("Arif", default_shift=self.morning.id, weekly_off=4)
        self.b = self.employee("Bina", branch=self.branch2, joining_date="2025-03-17", weekly_off=None,
                               pay_method="bank", bank_name="City Bank", bank_account_number="1234")
        # A: absent 3rd and 4th, paid leave 5th, unpaid leave 6th, late 10-12th, 2h overtime on 13th
        for d in MARCH:
            if d.weekday() == 4 or d.day in (3, 4, 5, 6, 26):
                continue
            if d.day in (10, 11, 12):
                self.attend(self.a, d, start=(9, 30))
            elif d.day == 13:
                self.attend(self.a, d, end=(19, 0))
            else:
                self.attend(self.a, d)
        for n, lt in ((5, self.annual), (6, self.unpaid)):
            req = self.ok(self.api("post", "/hrm/leave/", {"employee": self.a.id, "leave_type": lt,
                                                           "start_date": f"2025-03-0{n}", "end_date": f"2025-03-0{n}"},
                                   user=self.hr), 201)
            self.ok(self.api("post", f"/hrm/leave/{req['id']}/approve/", {}, user=self.hr))
        for d in MARCH[16:]:
            if d.day != 26:
                self.attend(self.b, d, start=(10, 0), end=(18, 0))
        # salaries
        self.ok(self.api("post", "/payroll/salaries/", {"employee": self.a.id, "basic": "31000", "components": [
            {"kind": "allowance", "name": "House rent", "amount": "6200"},
            {"kind": "deduction", "name": "Income tax", "amount": "500"}]}, user=self.hr), 201)
        self.ok(self.api("post", "/payroll/salaries/", {"employee": self.b.id, "basic": "15500"}, user=self.hr), 201)
        # 3,000 advance from cash, 1,000 a month
        self.ok(self.api("post", "/payroll/loans/", {"employee": self.a.id, "kind": "advance", "amount": "3000",
                                                     "installment": "1000", "given_on": "2025-02-20",
                                                     "paid_from": self.acc("cash").id}, user=self.hr), 201)

    def test_attendance_rules(self):
        a10 = Attendance.objects.get(employee=self.a, date=day(10))
        self.assertEqual((a10.late_minutes, a10.worked_minutes, a10.overtime_minutes), (30, 390, 0))
        a13 = Attendance.objects.get(employee=self.a, date=day(13))
        self.assertEqual((a13.late_minutes, a13.worked_minutes, a13.overtime_minutes), (0, 540, 120))
        s = services.month_summary([self.a, self.b], 2025, 3)
        sa, sb = s[self.a.id], s[self.b.id]
        self.assertEqual((sa["working_days"], sa["off_days"], sa["holidays"]), (26, 4, 1))
        self.assertEqual((sa["present"], sa["absent"], sa["paid_leave"], sa["unpaid_leave"]), (22, 2, 1, 1))
        self.assertEqual((sa["late_days"], sa["overtime_minutes"]), (3, 120))
        self.assertEqual((sb["not_employed"], sb["working_days"], sb["present"], sb["absent"]), (16, 14, 14, 0))
        # late-coming report
        rows = self.ok(self.api("get", "/hrm/attendance/?late=true&date_from=2025-03-01&date_to=2025-03-31",
                                user=self.hr))["results"]
        self.assertEqual(sorted(r["date"] for r in rows), ["2025-03-10", "2025-03-11", "2025-03-12"])

    def test_monthly_payroll_posts_balanced_entries(self):
        run = self.ok(self.api("post", "/payroll/runs/", {"year": 2025, "month": 3}, user=self.hr), 201)
        slips = {s["employee"]: s for s in self.ok(self.api("get", f"/payroll/runs/{run['id']}/payslips/", user=self.hr))}
        a, b = slips[self.a.id], slips[self.b.id]
        self.assertEqual((D(a["gross"]), D(a["day_rate"]), D(a["overtime_pay"])), (D("37200"), D("1200"), D("375")))
        self.assertEqual((D(a["absence_deduction"]), D(a["late_deduction"])), (D("3600"), D("1200")))
        self.assertEqual((D(a["earned"]), D(a["fixed_deduction_total"]), D(a["loan_deduction"]), D(a["net_pay"])),
                         (D("32775"), D("500"), D("1000"), D("31275")))
        self.assertEqual((D(b["not_employed_deduction"]), D(b["earned"]), D(b["net_pay"])), (D("8000"), D("7500"), D("7500")))
        self.assertEqual(D(run["net_total"]), D("38775"))
        # nothing posted while it is a draft
        self.assertFalse(JournalEntry.objects.filter(source_type__startswith="payroll").exists())

        self.ok(self.api("post", f"/payroll/runs/{run['id']}/approve/", {}, user=self.hr))
        entries = JournalEntry.objects.filter(source_type__startswith="payroll_", source_id=run["id"])
        self.assertEqual(entries.count(), 2)  # one per branch
        self.assertEqual({e.branch_id for e in entries}, {self.branch.id, self.branch2.id})
        self.assertEqual(self.bal("salaries"), D("40275"))
        self.assertEqual(self.bal("salaries_payable"), D("38775"))
        self.assertEqual(self.bal("payroll_deductions"), D("500"))
        self.assertEqual(self.bal("staff_advances"), D("2000"))  # 3000 given - 1000 recovered

        bank = self.acc("bank")
        self.ok(self.api("post", f"/payroll/runs/{run['id']}/pay/", {"account": bank.id, "paid_on": "2025-04-01"},
                         user=self.hr))
        self.assertEqual(self.bal("salaries_payable"), D("0"))
        self.assertEqual(self.bal("bank"), D("-38775"))
        self.assertEqual(self.bal("cash"), D("-3000"))
        for e in JournalEntry.objects.filter(restaurant=self.restaurant):
            lines = e.lines.all()
            self.assertEqual(sum(x.debit for x in lines), sum(x.credit for x in lines), e.number)
        # the loan is part-repaid and the payslip is visible to the employee's run list
        loan = self.ok(self.api("get", "/payroll/loans/", user=self.hr))["results"][0]
        self.assertEqual(D(loan["balance"]), D("2000"))
        sheet = self.ok(self.api("get", f"/payroll/runs/{run['id']}/bank-sheet/", user=self.hr))
        self.assertEqual([(r["code"], r["amount"]) for r in sheet["rows"]], [(self.b.code, "7500.00")])
        csv = self.api("get", f"/payroll/runs/{run['id']}/bank-sheet/?as=csv", user=self.hr)
        self.assertIn(b"1234,7500.00", csv.content)
        # posted once: approving or paying again is refused
        self.assertEqual(self.api("post", f"/payroll/runs/{run['id']}/approve/", {}, user=self.hr).status_code, 400)
        self.assertEqual(self.api("post", f"/payroll/runs/{run['id']}/pay/", {"account": bank.id, "paid_on": "2025-04-01"},
                                  user=self.hr).status_code, 400)

    def test_draft_adjustments_and_one_run_per_month(self):
        run = self.ok(self.api("post", "/payroll/runs/", {"year": 2025, "month": 3, "branch": self.branch2.id},
                               user=self.hr), 201)
        self.assertEqual(run["employees"], 1)  # branch 2 only
        slip = self.ok(self.api("get", f"/payroll/runs/{run['id']}/payslips/", user=self.hr))[0]
        slip = self.ok(self.api("patch", f"/payroll/payslips/{slip['id']}/", {"bonus": "500", "other_deduction": "200",
                                                                             "adjustment_note": "Eid"}, user=self.hr))
        self.assertEqual((D(slip["earned"]), D(slip["net_pay"])), (D("8000"), D("7800")))
        # a change in attendance shows after recalculating, and HR's bonus is kept
        Attendance.objects.filter(employee=self.b, date=day(31)).delete()
        run = self.ok(self.api("post", f"/payroll/runs/{run['id']}/recalculate/", {}, user=self.hr))
        self.assertEqual(D(run["net_total"]), D("7300"))
        # whole-restaurant run for March is refused while a branch run exists; another branch is fine
        self.assertEqual(self.api("post", "/payroll/runs/", {"year": 2025, "month": 3}, user=self.hr).status_code, 400)
        other = self.ok(self.api("post", "/payroll/runs/", {"year": 2025, "month": 3, "branch": self.branch.id},
                                 user=self.hr), 201)
        self.assertEqual(other["employees"], 1)
        self.assertEqual(self.api("post", "/payroll/runs/", {"year": 2099, "month": 1}, user=self.hr).status_code, 400)
        # approved runs are frozen; drafts can be deleted
        self.ok(self.api("post", f"/payroll/runs/{run['id']}/approve/", {}, user=self.hr))
        self.assertEqual(self.api("patch", f"/payroll/payslips/{slip['id']}/", {"bonus": "1"}, user=self.hr).status_code, 400)
        self.assertEqual(self.api("delete", f"/payroll/runs/{run['id']}/", user=self.hr).status_code, 400)
        self.assertEqual(self.api("delete", f"/payroll/runs/{other['id']}/", user=self.hr).status_code, 204)

    def test_roster_changes_the_month(self):
        # 3rd March becomes a day off: no longer absent
        self.ok(self.api("post", "/hrm/roster/", {"entries": [{"employee": self.a.id, "date": "2025-03-03",
                                                                "is_off": True}]}, user=self.hr))
        s = services.month_summary([self.a], 2025, 3)[self.a.id]
        self.assertEqual((s["absent"], s["working_days"]), (1, 25))
        week = self.ok(self.api("get", "/hrm/roster/?week=2025-03-05&branch=all", user=self.hr))
        self.assertEqual(week["week_start"], datetime.date(2025, 3, 3))
        row = next(r for r in week["employees"] if r["id"] == self.a.id)
        self.assertEqual([c["kind"] for c in row["days"]], ["off", "work", "work", "work", "off", "work", "work"])
        self.assertTrue(row["days"][0]["custom"])
        copied = self.ok(self.api("post", "/hrm/roster/copy-week/", {"from_week": "2025-03-03", "to_week": "2025-03-10"},
                                  user=self.hr))
        self.assertEqual(copied["copied"], 1)
        self.assertEqual(services.schedule_for(self.a, day(10))["kind"], "off")


class AttendanceAppTests(HrmBase):
    def setUp(self):
        super().setUp()
        self.emp = self.employee("Cash", user=self.cashier, default_shift=self.morning.id, weekly_off=None)
        AttendancePoint.objects.create(branch=self.branch, latitude=D("23.810300"), longitude=D("90.412500"),
                                       radius_m=150, qr_code="BRANCH-QR-1")

    def test_gps_and_qr_check_in(self):
        far = self.api("post", "/hrm/me/check-in/", {"latitude": "23.830000", "longitude": "90.412500"}, user=self.cashier)
        self.assertEqual(far.status_code, 400)
        self.assertIn("m from the branch", str(far.data))
        bad_qr = self.api("post", "/hrm/me/check-in/", {"qr": "WRONG"}, user=self.cashier)
        self.assertEqual(bad_qr.status_code, 400)
        att = self.ok(self.api("post", "/hrm/me/check-in/", {"latitude": "23.810400", "longitude": "90.412600"},
                               user=self.cashier))
        self.assertEqual(att["source"], "gps")
        self.assertEqual(self.api("post", "/hrm/me/check-in/", {"qr": "BRANCH-QR-1"}, user=self.cashier).status_code, 400)
        out = self.ok(self.api("post", "/hrm/me/check-out/", {"qr": "BRANCH-QR-1"}, user=self.cashier))
        self.assertIsNotNone(out["check_out"])
        me = self.ok(self.api("get", "/hrm/me/", user=self.cashier))
        self.assertEqual(me["employee"]["code"], self.emp.code)
        self.assertFalse(me["today"]["checked_in"])

    def test_self_service_needs_profile_and_module(self):
        self.assertEqual(self.api("get", "/hrm/me/", user=self.store).status_code, 404)  # no employee profile
        sub = self.restaurant.subscription
        sub.plan = self.starter
        sub.save()
        cashier = User.objects.get(pk=self.cashier.pk)
        self.assertEqual(self.api("get", "/hrm/me/", user=cashier).status_code, 403)
        self.assertEqual(self.api("get", "/hrm/employees/", user=User.objects.get(pk=self.hr.pk)).status_code, 403)

    def test_device_import(self):
        self.emp.device_id = "D7"
        self.emp.save()
        res = self.ok(self.api("post", "/hrm/attendance/import/", {
            "text": "id,time\nD7,2025-03-17 09:20\nD7,2025-03-17 17:05\nD7,2025-03-17 12:00\nX9,2025-03-17 09:00\n"},
            user=self.hr))
        self.assertEqual((res["days"], res["unknown_device_ids"]), (1, ["X9"]))
        att = Attendance.objects.get(employee=self.emp, date=day(17))
        self.assertEqual((att.source, att.late_minutes, att.early_leave_minutes), ("device", 20, 0))
        self.assertEqual(self.api("post", "/hrm/attendance/import/", {"text": "D7,2025-03-17 09:20"},
                                  user=self.manager).status_code, 403)

    def test_manual_night_shift(self):
        night = ShiftPattern.objects.create(restaurant=self.restaurant, name="Night", start_time=datetime.time(22),
                                            end_time=datetime.time(6), break_minutes=0)
        self.ok(self.api("post", "/hrm/roster/", {"entries": [{"employee": self.emp.id, "date": "2025-03-10",
                                                                "shift": night.id}]}, user=self.manager))
        att = self.ok(self.api("post", "/hrm/attendance/manual/", {"employee": self.emp.id, "date": "2025-03-10",
                                                                   "check_in": "22:00", "check_out": "07:00"},
                               user=self.manager))
        self.assertEqual((att["worked_minutes"], att["overtime_minutes"], att["shift_name"]), (540, 60, "Night"))
        HrSettings.objects.filter(restaurant=self.restaurant).update(min_overtime_minutes=90)
        att = self.ok(self.api("post", "/hrm/attendance/manual/", {"employee": self.emp.id, "date": "2025-03-10",
                                                                   "check_in": "22:00", "check_out": "07:00"},
                               user=self.manager))
        self.assertEqual(att["overtime_minutes"], 0)
        board = self.ok(self.api("get", "/hrm/attendance/day/?date=2025-03-10", user=self.manager))
        self.assertEqual(board["counts"]["present"], 1)


class LeaveAndScopeTests(HrmBase):
    def setUp(self):
        super().setUp()
        self.casual = self.ok(self.api("post", "/hrm/leave-types/", {"name": "Casual", "days_per_year": "2"},
                                       user=self.hr), 201)["id"]
        self.emp = self.employee("Cash", user=self.cashier, weekly_off=4)
        self.mgr_emp = self.employee("Manny", user=self.manager)
        self.far = self.employee("Uma", branch=self.branch2)

    def test_leave_balance_and_approval(self):
        # Wed-Fri: Friday is the weekly off, so 2 working days
        big = self.api("post", "/hrm/me/leave/", {"leave_type": self.casual, "start_date": "2025-03-05",
                                                  "end_date": "2025-03-10"}, user=self.cashier)
        self.assertEqual(big.status_code, 400)
        req = self.ok(self.api("post", "/hrm/me/leave/", {"leave_type": self.casual, "start_date": "2025-03-05",
                                                          "end_date": "2025-03-07"}, user=self.cashier), 201)
        self.assertEqual(D(req["days"]), D("2"))
        overlap = self.api("post", "/hrm/me/leave/", {"leave_type": self.casual, "start_date": "2025-03-06",
                                                      "end_date": "2025-03-06", "half_day": True}, user=self.cashier)
        self.assertEqual(overlap.status_code, 400)
        self.ok(self.api("post", f"/hrm/leave/{req['id']}/approve/", {"note": "ok"}, user=self.manager))
        bal = self.ok(self.api("get", f"/hrm/employees/{self.emp.id}/leave_balance/?year=2025", user=self.manager))
        self.assertEqual((bal[0]["used"], bal[0]["left"]), ("2.0", "0.0"))
        # the manager cannot approve their own leave
        own = self.ok(self.api("post", "/hrm/me/leave/", {"leave_type": self.casual, "start_date": "2025-04-01",
                                                          "end_date": "2025-04-01", "half_day": True},
                               user=self.manager), 201)
        self.assertEqual(self.api("post", f"/hrm/leave/{own['id']}/approve/", {}, user=self.manager).status_code, 403)
        self.ok(self.api("post", f"/hrm/leave/{own['id']}/approve/", {}, user=self.hr))
        me = self.ok(self.api("get", "/hrm/me/", user=self.cashier))
        self.assertEqual(me["leave"][0]["status"], "approved")

    def test_manager_sees_own_branch_only(self):
        rows = self.ok(self.api("get", "/hrm/employees/", user=self.manager))["results"]
        self.assertEqual({r["id"] for r in rows}, {self.emp.id, self.mgr_emp.id})
        self.assertEqual(self.api("get", f"/hrm/employees/{self.far.id}/", user=self.manager).status_code, 404)
        # a manager's new employee goes to their branch, whatever is sent
        made = self.ok(self.api("post", "/hrm/employees/", {"first_name": "New", "joining_date": "2025-03-01",
                                                            "branch": self.branch2.id}, user=self.manager), 201)
        self.assertEqual(made["branch"], self.branch.id)
        self.assertTrue(made["code"].startswith("EMP-"))
        self.assertEqual(self.api("get", "/payroll/runs/", user=self.manager).status_code, 403)
        self.assertEqual(self.api("get", "/hrm/employees/", user=self.cashier).status_code, 403)
        self.assertEqual(self.api("post", "/hrm/roster/", {"entries": [{"employee": self.far.id, "date": "2025-03-03",
                                                                        "is_off": True}]},
                                  user=self.manager).status_code, 403)

    def test_chart_gets_new_system_accounts(self):
        ensure_chart(self.restaurant)
        Account.objects.filter(restaurant=self.restaurant, system_key="staff_advances").delete()
        ensure_chart(self.restaurant)
        self.assertTrue(Account.objects.filter(restaurant=self.restaurant, system_key="staff_advances").exists())
        self.assertEqual(PayrollRun.objects.count(), 0)
