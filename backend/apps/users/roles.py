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


ALL_MODULES = [m.value for m in Module]

ROLE_MODULES = {
    Role.OWNER: set(ALL_MODULES),
    Role.MANAGER: set(ALL_MODULES),
    Role.CASHIER: {Module.OMS, Module.CRM},
    Role.WAITER: {Module.OMS},
    Role.CHEF: {Module.OMS},
    Role.STOREKEEPER: {Module.INVENTORY},
    Role.ACCOUNTANT: {Module.ACCOUNTS, Module.REPORTS},
    Role.HR: {Module.HRM},
}

# Roles that work inside one branch and must have a branch assigned.
BRANCH_ROLES = {Role.MANAGER, Role.CASHIER, Role.WAITER, Role.CHEF, Role.STOREKEEPER}

# Roles that may work for the whole restaurant (branch optional).
RESTAURANT_ROLES = {Role.ACCOUNTANT, Role.HR}

# Who can create / edit which roles.
CAN_MANAGE_ROLES = {
    Role.OWNER: {Role.MANAGER, Role.CASHIER, Role.WAITER, Role.CHEF, Role.STOREKEEPER, Role.ACCOUNTANT, Role.HR},
    Role.MANAGER: {Role.CASHIER, Role.WAITER, Role.CHEF, Role.STOREKEEPER},
}

USER_ADMIN_ROLES = set(CAN_MANAGE_ROLES)


def role_has_module(role, module):
    return module in ROLE_MODULES.get(role, set())


def manageable_roles(role):
    return CAN_MANAGE_ROLES.get(role, set())
