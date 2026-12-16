{
    "name": "SGC Attendance Deductions",
    "version": "19.0.1.0.1",
    "category": "Human Resources/Payroll",
    "summary": "Flags late arrival, early leave and absence against the working schedule "
               "and deducts them on the payslip; approved time off is never flagged",
    "depends": ["hr_attendance", "hr_holidays", "hr_payroll_community"],
    "data": [
        "security/ir.model.access.csv",
        "security/security.xml",
        "data/data.xml",
        "views/attendance_flag_views.xml",
    ],
    "license": "LGPL-3",
    "installable": True,
}
