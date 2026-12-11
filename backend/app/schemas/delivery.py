from marshmallow import Schema, fields, validate, validates_schema, ValidationError


class DeliveryEntrySchema(Schema):
    customer_id = fields.UUID(required=True)
    delivery_date = fields.Date(required=True)
    session = fields.String(required=True, validate=validate.OneOf(["morning", "evening"]))
    status = fields.String(required=True, validate=validate.OneOf(["delivered", "not_taken"]))
    entry_type = fields.String(
        required=False, allow_none=True, validate=validate.OneOf(["REGULAR", "ADD", "NOT_TAKEN"])
    )
    quantity_ml = fields.Integer(required=True, validate=validate.Range(min=0, max=100000))
    notes = fields.String(required=False, allow_none=True, validate=validate.Length(max=255))

    @validates_schema
    def validate_status_quantity(self, data, **kwargs):
        status = data.get("status")
        qty = data.get("quantity_ml", 0)
        if status == "not_taken" and qty != 0:
            raise ValidationError(
                {"quantity_ml": ["Not Taken status must have quantity_ml equal to 0."]}
            )
        if status == "delivered" and qty <= 0:
            raise ValidationError(
                {"quantity_ml": ["Delivered status must have quantity_ml greater than 0."]}
            )


class BulkDeliverySchema(Schema):
    delivery_date = fields.Date(required=True)
    session = fields.String(required=True, validate=validate.OneOf(["morning", "evening"]))
    entries = fields.List(
        fields.Nested(
            Schema.from_dict(
                {
                    "customer_id": fields.UUID(required=True),
                    "status": fields.String(
                        required=True, validate=validate.OneOf(["delivered", "not_taken"])
                    ),
                    "entry_type": fields.String(
                        required=False,
                        allow_none=True,
                        validate=validate.OneOf(["REGULAR", "ADD", "NOT_TAKEN"]),
                    ),
                    "quantity_ml": fields.Integer(
                        required=True, validate=validate.Range(min=0, max=100000)
                    ),
                    "notes": fields.String(
                        required=False, allow_none=True, validate=validate.Length(max=255)
                    ),
                }
            )
        ),
        required=True,
        validate=validate.Length(min=1, max=500),
    )

    @validates_schema
    def validate_entries(self, data, **kwargs):
        seen = set()
        for idx, entry in enumerate(data.get("entries", [])):
            cid = entry.get("customer_id")
            if cid in seen:
                raise ValidationError(
                    {"entries": [f"Duplicate customer_id at index {idx}."]}
                )
            seen.add(cid)
            status = entry.get("status")
            qty = entry.get("quantity_ml", 0)
            if status == "not_taken" and qty != 0:
                raise ValidationError(
                    {"entries": [f"Entry {idx}: Not Taken must have quantity_ml = 0."]}
                )
            if status == "delivered" and qty <= 0:
                raise ValidationError(
                    {"entries": [f"Entry {idx}: Delivered must have quantity_ml > 0."]}
                )


class AdminCorrectionSchema(Schema):
    status = fields.String(required=True, validate=validate.OneOf(["delivered", "not_taken"]))
    quantity_ml = fields.Integer(required=True, validate=validate.Range(min=0, max=100000))
    reason = fields.String(required=True, validate=validate.Length(min=5, max=1000))
    notes = fields.String(required=False, allow_none=True, validate=validate.Length(max=255))

    @validates_schema
    def validate_status_quantity(self, data, **kwargs):
        if data["status"] == "not_taken" and data["quantity_ml"] != 0:
            raise ValidationError(
                {"quantity_ml": ["Not Taken status must have quantity_ml equal to 0."]}
            )
        if data["status"] == "delivered" and data["quantity_ml"] <= 0:
            raise ValidationError(
                {"quantity_ml": ["Delivered status must have quantity_ml greater than 0."]}
            )


class CustomerCorrectionRequestSchema(Schema):
    consumption_id = fields.UUID(required=False, allow_none=True)
    requested_date = fields.Date(required=True)
    session = fields.String(required=True, validate=validate.OneOf(["morning", "evening"]))
    requested_status = fields.String(
        required=True, validate=validate.OneOf(["delivered", "not_taken"])
    )
    requested_quantity_ml = fields.Integer(
        required=True, validate=validate.Range(min=0, max=100000)
    )
    reason = fields.String(required=True, validate=validate.Length(min=5, max=1000))

    @validates_schema
    def validate_status_quantity(self, data, **kwargs):
        if data["requested_status"] == "not_taken" and data["requested_quantity_ml"] != 0:
            raise ValidationError(
                {"requested_quantity_ml": ["Not Taken must have requested_quantity_ml = 0."]}
            )
        if data["requested_status"] == "delivered" and data["requested_quantity_ml"] <= 0:
            raise ValidationError(
                {"requested_quantity_ml": ["Delivered must have requested_quantity_ml > 0."]}
            )


class CorrectionReviewSchema(Schema):
    decision = fields.String(required=True, validate=validate.OneOf(["approve", "reject"]))
    review_notes = fields.String(required=True, validate=validate.Length(min=3, max=1000))
