"""Roles and the role -> module permission matrix.

A user can open a module only if BOTH are true:
  * the restaurant's plan includes the module (Plan.modules)
  * the user's role is allowed in the module (ROLE_MODULES below)
"""
from django.db import models


class Role(models.TextChoices):
    ROOT = "root", "Root (Super Admin)"
    OWNER = "owner", "Restaurant Owner"
    MANAGER = "manager", "Branch Manager"
    CASHIER = "cashier", "Cashier"
    WAITER = "waiter", "Waiter"
    CHEF = "chef", "Chef"
    RIDER = "rider", "Delivery rider"
    STOREKEEPER = "storekeeper", "Storekeeper"
    ACCOUNTANT = "accountant", "Accountant"
    HR = "hr", "HR Officer"


class Module(models.TextChoices):
    OMS = "oms", "Orders / POS"
    INVENTORY = "inventory", "Inventory"
    ACCOUNTS = "accounts", "Accounts"
    HRM = "hrm", "HRM & Payroll"
    CRM = "crm", "CRM & Loyalty"
    REPORTS = "reports", "Reports"
    API = "api", "API / Online-order integrations"
    WEBSITE = "website", "Restaurant website"


ALL_MODULES = [m.value for m in Module]

ROLE_MODULES = {
    Role.OWNER: set(ALL_MODULES),
    Role.MANAGER: set(ALL_MODULES) - {Module.API, Module.WEBSITE},
    Role.CASHIER: {Module.OMS, Module.CRM},
    Role.WAITER: {Module.OMS},
    Role.CHEF: {Module.OMS},
    Role.RIDER: {Module.OMS},
    Role.STOREKEEPER: {Module.INVENTORY},
    Role.ACCOUNTANT: {Module.ACCOUNTS, Module.REPORTS},
    Role.HR: {Module.HRM, Module.REPORTS},
}

# Roles that work in the POS / order screens (Phase 2)
OMS_ROLES = {Role.OWNER, Role.MANAGER, Role.CASHIER, Role.WAITER, Role.CHEF}
ORDER_TAKERS = {Role.OWNER, Role.MANAGER, Role.CASHIER, Role.WAITER}
CASH_HANDLERS = {Role.OWNER, Role.MANAGER, Role.CASHIER}
SUPERVISORS = {Role.OWNER, Role.MANAGER}
KITCHEN_ROLES = {Role.OWNER, Role.MANAGER, Role.CHEF}

# Inventory & purchasing (Phase 3)
INVENTORY_ROLES = {Role.OWNER, Role.MANAGER, Role.STOREKEEPER}

# Accounts (Phase 4): managers see their branch's books and record expenses;
# the owner and accountants keep the books (vouchers, approvals, closing).
ACCOUNTS_ROLES = {Role.OWNER, Role.MANAGER, Role.ACCOUNTANT}
BOOKKEEPERS = {Role.OWNER, Role.ACCOUNTANT}

# HRM & payroll (Phase 5): managers run their branch's roster, attendance and leave;
# HR and the owner handle everyone, salaries and payroll.
HR_ROLES = {Role.OWNER, Role.MANAGER, Role.HR}
HR_ADMINS = {Role.OWNER, Role.HR}

# CRM & loyalty (Phase 6): the front desk (cashier) looks up customers and takes bookings;
# the owner and managers run coupons, tiers, campaigns and settings.
CRM_ROLES = {Role.OWNER, Role.MANAGER, Role.CASHIER}
CRM_ADMINS = {Role.OWNER, Role.MANAGER}

# Roles that work inside one branch and must have a branch assigned.
BRANCH_ROLES = {Role.MANAGER, Role.CASHIER, Role.WAITER, Role.CHEF, Role.STOREKEEPER, Role.RIDER}

# Roles that may work for the whole restaurant (branch optional).
RESTAURANT_ROLES = {Role.ACCOUNTANT, Role.HR}

# Who can create / edit which roles.
CAN_MANAGE_ROLES = {
    Role.OWNER: {Role.MANAGER, Role.CASHIER, Role.WAITER, Role.CHEF, Role.STOREKEEPER, Role.RIDER, Role.ACCOUNTANT, Role.HR},
    Role.MANAGER: {Role.CASHIER, Role.WAITER, Role.CHEF, Role.STOREKEEPER, Role.RIDER},
}

USER_ADMIN_ROLES = set(CAN_MANAGE_ROLES)


def role_has_module(role, module):
    return module in ROLE_MODULES.get(role, set())


def manageable_roles(role):
    return CAN_MANAGE_ROLES.get(role, set())
