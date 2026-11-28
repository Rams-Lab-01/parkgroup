# -*- coding: utf-8 -*-
# Part of SGC UI Brand Palette (standalone, v19.0.2.0.0).
from odoo import models


class IrUiMenu(models.Model):
    """Best-effort SGC brand icons for known target-module menus.

    This module declares NO dependency on any of the target modules
    named in `_SGC_BRAND_ICONS` below (crm, hr_payroll_community,
    sgc_hr_memos, ...) — v1.x of this module required all of them as
    hard `depends`, which pulled ~20 unrelated apps into any
    installation. As of v2.0.0 this module is standalone
    (`depends: ['base', 'web', 'base_setup']` only).

    Every lookup below uses `raise_if_not_found=False`, so a menu from
    a module that is not installed is silently skipped — no error, no
    hard dependency. `_register_hook` runs on every registry build
    (every restart, every install/upgrade of *anything*), so as soon as
    a target module IS installed, its icon self-heals on the very next
    registry rebuild without requiring this module to be reinstalled.

    Add or remove entries in `_SGC_BRAND_ICONS` freely — no manifest
    change needed, since this dict is the only place icons are wired.
    """
    _inherit = 'ir.ui.menu'

    _SGC_BRAND_ICONS = {
        # 28 tiles cropped from the Park Group icon sheet (2026-11-09).
        'base.menu_administration': 'sgc_ui_brand_palette,static/icons/sheet_settings.png',
        'base.menu_management': 'sgc_ui_brand_palette,static/icons/sheet_apps.png',
        'utm.menu_link_tracker_root': 'sgc_ui_brand_palette,static/icons/sheet_link_tracker.png',
        'mail.menu_root_discuss': 'sgc_ui_brand_palette,static/icons/sheet_discuss.png',
        'calendar.mail_menu_calendar': 'sgc_ui_brand_palette,static/icons/sheet_calendar.png',
        'contacts.menu_contacts': 'sgc_ui_brand_palette,static/icons/sheet_contacts.png',
        'account.menu_finance': 'sgc_ui_brand_palette,static/icons/sheet_accounting.png',
        'crm.crm_menu_root': 'sgc_ui_brand_palette,static/icons/sheet_crm.png',
        'spreadsheet_dashboard.spreadsheet_dashboard_menu_root': 'sgc_ui_brand_palette,static/icons/sheet_dashboards.png',
        'website.menu_website_configuration': 'sgc_ui_brand_palette,static/icons/sheet_website.png',
        'kyc_management.menu_kyc_enhanced_root': 'sgc_ui_brand_palette,static/icons/sheet_kyc_enhanced.png',
        'maintenance.menu_maintenance_title': 'sgc_ui_brand_palette,static/icons/sheet_maintenance.png',
        'survey.menu_surveys': 'sgc_ui_brand_palette,static/icons/sheet_surveys.png',
        'hr.menu_hr_root': 'sgc_ui_brand_palette,static/icons/sheet_employees.png',
        'project.menu_main_pm': 'sgc_ui_brand_palette,static/icons/sheet_project.png',
        'project_todo.menu_todo_todos': 'sgc_ui_brand_palette,static/icons/sheet_todo.png',
        'purchase.menu_purchase_root': 'sgc_ui_brand_palette,static/icons/sheet_purchase.png',
        'sgc_appraisal.hr_appraisal_menu_root': 'sgc_ui_brand_palette,static/icons/sheet_appraisal.png',
        'sale.sale_menu_root': 'sgc_ui_brand_palette,static/icons/sheet_sales.png',
        'sgc_offplan_rental_property_management.main_menu_rental_management': 'sgc_ui_brand_palette,static/icons/sheet_property_management.png',
        'sgc_realestate_brokerage_template.menu_realestate_root': 'sgc_ui_brand_palette,static/icons/sheet_real_estate.png',
        'sgc_broker_registration.menu_sgc_broker_root': 'sgc_ui_brand_palette,static/icons/sheet_broker_registration.png',
        'hr_holidays.menu_hr_holidays_root': 'sgc_ui_brand_palette,static/icons/sheet_time_off.png',
        'hr_payroll_community.menu_hr_payroll_community_root': 'sgc_ui_brand_palette,static/icons/sheet_payroll.png',
        'eh_uae_payroll_wps.menu_eh_uae_wps_root': 'sgc_ui_brand_palette,static/icons/sheet_uae_wps.png',
        'hr_attendance.menu_hr_attendance_root': 'sgc_ui_brand_palette,static/icons/sheet_attendances.png',
        'sgc_project_costing.menu_project_costing_root': 'sgc_ui_brand_palette,static/icons/sheet_project_costing.png',
        'sgc_sales_compliance_gate.menu_compliance_root': 'sgc_ui_brand_palette,static/icons/sheet_compliance.png',
        # Not currently root menus on this tenant; kept for other installs.
        'hr_recruitment.menu_hr_recruitment_root': 'sgc_ui_brand_palette,static/icons/core_recruitment.png',
        'sgc_employment_certificate.menu_hr_employment_certificates': 'sgc_ui_brand_palette,static/icons/sgc_employment_certificate.png',
        'sgc_hr_memos.menu_hr_memo_root': 'sgc_ui_brand_palette,static/icons/sgc_hr_memos.png',
        'sgc_invoicing_dashboard.menu_sgc_sales_invoicing_dashboard': 'sgc_ui_brand_palette,static/icons/sgc_invoicing_dashboard.png',
    }

    def _register_hook(self):
        super()._register_hook()
        self._apply_sgc_brand_icons()

    def _apply_sgc_brand_icons(self):
        for xmlid, icon in self._SGC_BRAND_ICONS.items():
            menu = self.env.ref(xmlid, raise_if_not_found=False)
            if menu and menu.web_icon != icon:
                menu.web_icon = icon
