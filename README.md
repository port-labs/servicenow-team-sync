# ServiceNow User Group Sync

Sync ServiceNow users enriched with their group memberships to [Port](https://getport.io) via webhook ingestion.

- **No infrastructure required** - runs directly via GitHub Actions or locally
- **Group enrichment** - attaches each user's `sys_user_grmember` records as a `__groups` array
- **Full control** - customize how to map groups (teams, relations, properties) via Port's JQ mapping
- **Zero setup complexity** - ideal for organizations wanting ServiceNow user-group data without complex infrastructure

## Overview

This solution:
- Is written in Python using httpx for async HTTP.
- Runs as a GitHub workflow at configurable periodic intervals.
- Fetches memberships and users from ServiceNow's Table API.
- Enriches each user with a `__groups` array built from `sys_user_grmember`.
- Sends the raw enriched user data to a Port webhook for flexible JQ-based entity mapping.
- Can be deployed via:
  - GitHub Actions for automated periodic sync.
  - Local installation for development and testing.

### ServiceNow setup

This integration requires a ServiceNow user with access to the Table API (`/api/now/table`). Keep the following credentials handy:

- `SERVICENOW_URL`: Your ServiceNow instance URL (e.g., `https://your-instance.service-now.com`)
- `SERVICENOW_USERNAME`: ServiceNow username
- `SERVICENOW_PASSWORD`: ServiceNow password

### Port setup

#### 1. Port credentials

To get your Port credentials, go to your Port application, click on your profile picture in the top right corner, and select Credentials. Here you can view and copy your CLIENT_ID and CLIENT_SECRET:

![Port credentials modal](/images/credentials-modal.png)

#### 2. Create the blueprint

Create a blueprint in Port to receive the user data. Below is an example - customize it to fit your needs:

<details>
<summary><b>servicenowUser (example)</b></summary>

```json
{
  "identifier": "servicenowUser",
  "title": "ServiceNow User",
  "icon": "User",
  "schema": {
    "properties": {
      "email": {
        "title": "Email",
        "type": "string"
      },
      "userName": {
        "title": "Username",
        "type": "string"
      },
      "firstName": {
        "title": "First Name",
        "type": "string"
      },
      "lastName": {
        "title": "Last Name",
        "type": "string"
      },
      "title": {
        "title": "Title",
        "type": "string"
      },
      "department": {
        "title": "Department",
        "type": "string"
      },
      "active": {
        "title": "Active",
        "type": "boolean"
      }
    }
  },
  "mirrorProperties": {},
  "calculationProperties": {},
  "aggregationProperties": {},
  "relations": {}
}
```

</details>

If you want to use ServiceNow groups as Port teams, add `"ownership": {"type": "Direct"}` to the blueprint.

#### 3. Create the webhook

![Create webhook](/images/create-webhook-e8a20552115f994c03412cbb90cd3d1b.png)

1. Navigate to **Data Sources** in Port and click **+ Data Source**.
2. Select **Webhook** and give it a name (e.g., "ServiceNow User Group Sync").
3. Copy the **Webhook URL** - this is your `PORT_WEBHOOK_INGEST_URL`.

#### 4. Add test event

In the webhook's **Test Event** section, paste the following sample payload. This represents a single enriched user record as sent by the script:

```json
{
  "headers": {},
  "body": {
    "sys_id": {"value": "5137153cc611227c000bbd1bd8cd2005", "display_value": "5137153cc611227c000bbd1bd8cd2005"},
    "name": {"value": "Fred Luddy", "display_value": "Fred Luddy"},
    "email": {"value": "fred.luddy@example.com", "display_value": "fred.luddy@example.com"},
    "user_name": {"value": "fred.luddy", "display_value": "fred.luddy"},
    "first_name": {"value": "Fred", "display_value": "Fred"},
    "last_name": {"value": "Luddy", "display_value": "Luddy"},
    "title": {"value": "Programmer", "display_value": "Programmer"},
    "department": {"value": "221f3db5c6112284009f4becd3039cc9", "display_value": "Development"},
    "active": {"value": "true", "display_value": "true"},
    "__groups": [
      {"value": "a715cd759f2002002920bde8132e7018", "display_value": "Network"},
      {"value": "287ebd7da9fe198100f92cc8d1d2154e", "display_value": "Hardware"}
    ]
  },
  "queryParams": {}
}
```

#### 5. Configure the mapping

In the webhook's **Mapping** tab, add a mapping configuration. The script sends one enriched `sys_user` record per request with a `__groups` array containing the user's group memberships.

Below is an example mapping. Customize it based on how you want to use the group data:

```json
[
  {
    "blueprint": "servicenowUser",
    "entity": {
      "identifier": ".body.sys_id.value",
      "title": ".body.name.display_value",
      "properties": {
        "email": ".body.email.display_value",
        "userName": ".body.user_name.display_value",
        "firstName": ".body.first_name.display_value",
        "lastName": ".body.last_name.display_value",
        "title": ".body.title.display_value",
        "department": ".body.department.display_value",
        "active": ".body.active.value | if . == \"true\" then true else false end"
      }
    }
  }
]
```

The `__groups` array is available at `.body.__groups` in the mapping. Each entry is a `{"value": "<sys_id>", "display_value": "<group_name>"}` object. How you use it depends on your use case:

<details>
<summary><b>Option A: Map groups as Port teams</b></summary>

This maps ServiceNow groups to Port's built-in team ownership system. Users will appear as members of their ServiceNow groups in Port's team views.

**Prerequisites:**
- Add `"ownership": {"type": "Direct"}` to your `servicenowUser` blueprint
- `_team` entities will be created automatically from the group data

**Mapping:**

```json
[
  {
    "blueprint": "_team",
    "filter": ".body.__groups | length > 0",
    "entity": {
      "identifier": ".body.__groups[].display_value | gsub(\" \"; \"_\")",
      "title": ".body.__groups[].display_value"
    }
  },
  {
    "blueprint": "servicenowUser",
    "entity": {
      "identifier": ".body.sys_id.value",
      "title": ".body.name.display_value",
      "team": "[.body.__groups[].display_value | gsub(\" \"; \"_\")]",
      "properties": {
        "email": ".body.email.display_value",
        "userName": ".body.user_name.display_value",
        "firstName": ".body.first_name.display_value",
        "lastName": ".body.last_name.display_value",
        "title": ".body.title.display_value",
        "department": ".body.department.display_value",
        "active": ".body.active.value | if . == \"true\" then true else false end"
      }
    }
  }
]
```

</details>

<details>
<summary><b>Option B: Map groups as a string property</b></summary>

This stores group names as a comma-separated string on the user entity.

**Prerequisites:**
- Add a `groups` property of type `string` to your blueprint

**Mapping:**

```json
[
  {
    "blueprint": "servicenowUser",
    "entity": {
      "identifier": ".body.sys_id.value",
      "title": ".body.name.display_value",
      "properties": {
        "email": ".body.email.display_value",
        "userName": ".body.user_name.display_value",
        "firstName": ".body.first_name.display_value",
        "lastName": ".body.last_name.display_value",
        "title": ".body.title.display_value",
        "department": ".body.department.display_value",
        "active": ".body.active.value | if . == \"true\" then true else false end",
        "groups": "[.body.__groups[].display_value] | join(\", \")"
      }
    }
  }
]
```

</details>

<details>
<summary><b>Option C: Map groups as a relation</b></summary>

This creates separate group entities and links users to them via a relation for full catalog navigation.

**Prerequisites:**
- Create a `servicenowGroup` blueprint
- Add a `groups` relation (many: true, target: `servicenowGroup`) to your `servicenowUser` blueprint

**Mapping:**

```json
[
  {
    "blueprint": "servicenowGroup",
    "filter": ".body.__groups | length > 0",
    "entity": {
      "identifier": ".body.__groups[].value",
      "title": ".body.__groups[].display_value"
    }
  },
  {
    "blueprint": "servicenowUser",
    "entity": {
      "identifier": ".body.sys_id.value",
      "title": ".body.name.display_value",
      "relations": {
        "groups": "[.body.__groups[].value]"
      },
      "properties": {
        "email": ".body.email.display_value",
        "userName": ".body.user_name.display_value",
        "firstName": ".body.first_name.display_value",
        "lastName": ".body.last_name.display_value",
        "title": ".body.title.display_value",
        "department": ".body.department.display_value",
        "active": ".body.active.value | if . == \"true\" then true else false end"
      }
    }
  }
]
```

</details>

<details>
<summary><b>Option D: Map groups as an array property</b></summary>

This stores group names as an array of strings on the user entity.

**Prerequisites:**
- Add a `groups` property to your blueprint:
```json
"groups": {
  "title": "Groups",
  "type": "array",
  "items": {
    "type": "string"
  }
}
```

**Mapping:**

```json
[
  {
    "blueprint": "servicenowUser",
    "entity": {
      "identifier": ".body.sys_id.value",
      "title": ".body.name.display_value",
      "properties": {
        "email": ".body.email.display_value",
        "userName": ".body.user_name.display_value",
        "firstName": ".body.first_name.display_value",
        "lastName": ".body.last_name.display_value",
        "title": ".body.title.display_value",
        "department": ".body.department.display_value",
        "active": ".body.active.value | if . == \"true\" then true else false end",
        "groups": "[.body.__groups[].display_value]"
      }
    }
  }
]
```

</details>

#### 6. Test the mapping

Click **Test Mapping** in Port to verify the configuration produces the expected entity.

## Installation

### GitHub Actions

1. Fork or copy this repository.

2. Add the following secrets to your GitHub repository (**Settings > Secrets and variables > Actions**):
   - `SERVICENOW_URL`
   - `SERVICENOW_USERNAME`
   - `SERVICENOW_PASSWORD`
   - `PORT_WEBHOOK_INGEST_URL`

3. The included workflow (`.github/workflows/sync-servicenow-user-groups.yml`) runs automatically every 2 hours. You can also trigger it manually from the **Actions** tab.

   To change the sync frequency, edit the cron expression:

   ```yaml
   on:
     schedule:
       - cron: "0 */2 * * *"  # every 2 hours
   ```

### Local installation

1. Clone the repository:

   ```bash
   git clone <repository-url>
   cd servicenow-team-sync
   ```

2. Install dependencies using Poetry:

   ```bash
   pip install poetry
   make install
   ```

3. Set the required environment variables:

   ```bash
   export SERVICENOW_URL="https://your-instance.service-now.com"
   export SERVICENOW_USERNAME="admin"
   export SERVICENOW_PASSWORD="your-password"
   export PORT_WEBHOOK_INGEST_URL="https://ingest.getport.io/your-webhook-id"
   ```

4. Run the sync:

   ```bash
   make run
   ```

## How it works

The integration follows these steps:

1. **Sanity check** - verifies connectivity to the ServiceNow instance.
2. **Membership fetch** - paginates through `sys_user_grmember` to build an in-memory lookup of `user_sys_id -> [group objects]`.
3. **User sync** - fetches all `sys_user` records, attaches `__groups` from the membership lookup, and sends each enriched record to the webhook.

### Data flow

```
ServiceNow                        Script                           Port
-----------                        ------                           ----
sys_user_grmember  ------>  group lookup (in-memory)
sys_user  ------------------->  enrich with __groups  ------>  entities (per your mapping)
                                POST raw user data
```

### Available fields

The script fetches only whitelisted fields from `sys_user` (via `sysparm_fields`) to avoid leaking sensitive data like passwords. Each field is a `{"value": ..., "display_value": ...}` object. Available fields:

| Field | Description |
|---|---|
| `sys_id` | Unique identifier |
| `name` | Full name |
| `first_name` | First name |
| `last_name` | Last name |
| `email` | Email address |
| `user_name` | Login username |
| `title` | Job title |
| `department` | Department |
| `company` | Company |
| `manager` | Manager |
| `location` | Location |
| `phone` | Phone number |
| `active` | Whether the user is active |
| `vip` | VIP status |
| `roles` | Assigned roles |
| `last_login_time` | Last login timestamp |
| `sys_created_on` | Record creation date |
| `__groups` | Array of group objects (added by enrichment) |

## Troubleshooting

**Instance hibernating**
- ServiceNow dev instances hibernate after inactivity. The script detects this and shows a clear error. Wake the instance at [developer.servicenow.com](https://developer.servicenow.com).

**Users without groups**
- Users with no `sys_user_grmember` records get `__groups: []`. This is valid - the mapping can handle empty arrays.
