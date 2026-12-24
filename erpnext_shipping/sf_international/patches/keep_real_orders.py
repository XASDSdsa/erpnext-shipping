"""The test switch did nothing until now and was hidden with a default of 1: sites book real orders whatever it says.
It works from this version on, so existing sites keep booking real orders until someone ticks it."""

import frappe


def execute():
	frappe.db.set_single_value("SF International Settings", "use_test_environment", 0)
