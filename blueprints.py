GROUP_BLUEPRINT = {
    "identifier": "servicenowGroup",
    "title": "ServiceNow Group",
    "icon": "Service",
    "schema": {
        "properties": {
            "description": {"title": "Description", "type": "string"},
            "isActive": {"title": "Is Active", "type": "boolean"},
            "createdOn": {
                "title": "Created On",
                "type": "string",
                "format": "date-time",
            },
            "createdBy": {"title": "Created By", "type": "string"},
        },
        "required": [],
    },
    "relations": {},
}

USER_BLUEPRINT = {
    "identifier": "servicenowUser",
    "title": "ServiceNow User",
    "icon": "User",
    "ownership": {"type": "Direct"},
    "teamInheritance": {"path": "team"},
    "schema": {
        "properties": {
            "email": {
                "title": "Email",
                "type": "string",
                "format": "email",
            },
            "userName": {"title": "Username", "type": "string"},
            "active": {"title": "Active", "type": "boolean"},
        },
        "required": [],
    },
    "relations": {},
}
