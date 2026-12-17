from odoo import api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools.translate import _

class DeviceCategory(models.Model):
    _name = "service.desk.device.category"
    _description = "Device Category"
    _parent_store = True
    _rec_name = "complete_name"
    _order = "complete_name"

    name = fields.Char(required=True)
    complete_name = fields.Char(
        string="Full Path",
        compute="_compute_complete_name",
        recursive=True,
        store=True,
    )

    parent_id = fields.Many2one(
        "service.desk.device.category",
        string="Parent Category",
        index=True,
        ondelete="cascade"
    )

    parent_path = fields.Char(index=True)
    child_ids = fields.One2many(
        "service.desk.device.category",
        "parent_id",
        string="Child Categories",
    )

    def _build_full_path(self, seen=None):
        self.ensure_one()
        seen = set() if seen is None else seen
        if self.id in seen:
            return self.name or ""
        seen.add(self.id)
        if self.parent_id:
            return f"{self.parent_id._build_full_path(seen)} / {self.name}"
        return self.name or ""

    @api.depends("name", "parent_id.complete_name")
    def _compute_complete_name(self):
        for category in self:
            category.complete_name = category._build_full_path()

    @api.constrains("parent_id")
    def _check_category_recursion(self):
        if self._has_cycle():
            raise ValidationError(_("You cannot create recursive device categories."))