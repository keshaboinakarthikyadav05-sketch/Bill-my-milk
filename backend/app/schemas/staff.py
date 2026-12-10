from marshmallow import Schema, fields, validate


class StaffCreateSchema(Schema):
    full_name = fields.String(required=True, validate=validate.Length(min=2, max=120))
    username = fields.String(required=True, validate=validate.Length(min=3, max=80))
    email = fields.String(required=False, allow_none=True, validate=validate.Length(max=160))
    phone = fields.String(required=True, validate=validate.Length(min=10, max=20))
    address = fields.String(required=False, allow_none=True, validate=validate.Length(max=500))
    assigned_area = fields.String(
        required=False, allow_none=True, validate=validate.Length(max=120)
    )
    joining_date = fields.Date(required=True)
    is_active = fields.Boolean(load_default=True)
    can_record_payments = fields.Boolean(load_default=False)
    initial_password = fields.String(
        required=False, allow_none=True, validate=validate.Length(min=8, max=128)
    )


class StaffUpdateSchema(Schema):
    full_name = fields.String(validate=validate.Length(min=2, max=120))
    email = fields.String(allow_none=True, validate=validate.Length(max=160))
    phone = fields.String(validate=validate.Length(min=10, max=20))
    address = fields.String(allow_none=True, validate=validate.Length(max=500))
    assigned_area = fields.String(allow_none=True, validate=validate.Length(max=120))
    joining_date = fields.Date()
    is_active = fields.Boolean()
    can_record_payments = fields.Boolean()


class StaffAssignCustomersSchema(Schema):
    staff_id = fields.UUID(required=True)
    customer_ids = fields.List(
        fields.UUID(), required=True, validate=validate.Length(min=1, max=200)
    )
    effective_from = fields.Date(required=False, allow_none=True)
    notes = fields.String(required=False, allow_none=True, validate=validate.Length(max=255))


class StaffRouteAddItemSchema(Schema):
    customer_id = fields.UUID(required=True)
    position = fields.Integer(
        required=False, allow_none=True, validate=validate.Range(min=1, max=1000)
    )
    notes = fields.String(required=False, allow_none=True, validate=validate.Length(max=255))


class StaffRouteReorderSchema(Schema):
    item_ids = fields.List(
        fields.UUID(), required=True, validate=validate.Length(min=1, max=500)
    )


class StaffRouteStartSchema(Schema):
    date = fields.Date(required=False, allow_none=True)


class StaffRouteCompletionSchema(Schema):
    customer_id = fields.UUID(required=True)
    date = fields.Date(required=False, allow_none=True)
    is_completed = fields.Boolean(required=True)
    notes = fields.String(required=False, allow_none=True, validate=validate.Length(max=255))
