# ServiceNow Team Sync

Sync ServiceNow users and their group memberships to [Port](https://getport.io) via webhook ingestion.

- **No infrastructure required** - runs directly via GitHub Actions or locally
- **Team enrichment** - automatically maps ServiceNow group memberships to Port teams
- **Full control** - customize which fields to include via Port's JQ mapping
- **Zero setup complexity** - ideal for organizations wanting ServiceNow user-team data without complex infrastructure

## Overview

This solution:
- Is written in Python using httpx for async HTTP.
- Runs as a GitHub workflow at configurable periodic intervals.
- Fetches memberships and users from ServiceNow's Table API.
- Enriches each user with a `__teams` array built from `sys_user_grmember`.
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

Create the following blueprint in Port before syncing:

<details>
<summary><b>servicenowUser</b></summary>

```json
{
  "identifier": "servicenowUser",
  "title": "ServiceNow User",
  "icon": "User",
  "ownership": {
    "type": "Direct"
  },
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

The `servicenowUser` blueprint has `ownership.type: Direct`, which enables the `team` meta-property on its entities.

#### 3. Create the webhook

![Create webhook](/images/create-webhook-e8a20552115f994c03412cbb90cd3d1b.png)

1. Navigate to **Data Sources** in Port and click **+ Data Source**.
2. Select **Webhook** and give it a name (e.g., "ServiceNow Team Sync").
3. Copy the **Webhook URL** - this is your `PORT_WEBHOOK_INGEST_URL`.

#### 4. Add test event

In the webhook's **Test Event** section, paste the following sample payload. This represents an enriched user record as sent by the script:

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
    "__teams": [
      {"value": "a715cd759f2002002920bde8132e7018", "display_value": "Network"},
      {"value": "287ebd7da9fe198100f92cc8d1d2154e", "display_value": "Hardware"}
    ]
  },
  "queryParams": {}
}
```

#### 5. Configure the mapping

In the webhook's **Mapping** tab, add the following configuration. This tells Port how to transform the raw ServiceNow user records into entities.

The script sends the raw `sys_user` record with an added `__teams` array containing the user's group memberships. Each field is a `{"value": ..., "display_value": ...}` object (because the script fetches with `sysparm_display_value=all`).

```json
[
  {
    "blueprint": "_team",
    "entity": {
      "identifier": ".body.__teams[].display_value | gsub(\" \"; \"_\")",
      "title": ".body.__teams[].display_value"
    }
  },
  {
    "blueprint": "servicenowUser",
    "entity": {
      "identifier": ".body.sys_id.value",
      "title": ".body.name.display_value",
      "team": "[.body.__teams[].display_value | gsub(\" \"; \"_\")]",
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

**Note:** The `_team` mapping creates team entities from each user's `__teams` array. Port deduplicates teams automatically - if multiple users share the same team, it is only created once. The `_team` identifier uses `gsub(" "; "_")` to replace spaces with underscores, matching the `team` field on the user mapping.

#### 6. Test the mapping

Click **Test Mapping** in Port to verify the configuration. You should see:

- A `_team` entity for each group in `__teams` (e.g., "Network" and "Hardware")
- A `servicenowUser` entity for "Fred Luddy" with `team: ["Network", "Hardware"]`

## Installation

### GitHub Actions

1. Fork or copy this repository.

2. Add the following secrets to your GitHub repository (**Settings > Secrets and variables > Actions**):
   - `SERVICENOW_URL`
   - `SERVICENOW_USERNAME`
   - `SERVICENOW_PASSWORD`
   - `PORT_WEBHOOK_INGEST_URL`

3. The included workflow (`.github/workflows/sync-servicenow-teams.yml`) runs automatically every 2 hours. You can also trigger it manually from the **Actions** tab.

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
3. **User sync** - fetches all `sys_user` records, attaches `__teams` from the membership lookup, and sends each enriched record to the webhook. Port's mapping creates `_team` and `servicenowUser` entities from the same payload.

### Data flow

```
ServiceNow                        Script                              Port
-----------                        ------                              ----
sys_user_grmember  ------>  membership lookup (in-memory)
sys_user  ------------------->  enrich with __teams  ------>  _team entities (from __teams)
                                POST raw user data            servicenowUser (with team)
```

### Customizing the mapping

The mapping configuration above is a starting point. You can customize it in Port's webhook UI to:

- Add more properties from the raw ServiceNow data (see [available fields](#available-fields))
- Change identifier formats
- Add relations between blueprints
- Filter records (e.g., only active users)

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
| `__teams` | Array of group objects (added by enrichment) |

## Troubleshooting

**Instance hibernating**
- ServiceNow dev instances hibernate after inactivity. The script detects this and shows a clear error. Wake the instance at [developer.servicenow.com](https://developer.servicenow.com).

**Some teams not created**
- Group names with special characters (`>`, `$`, etc.) may cause issues with Port identifiers. Adjust the `gsub` in the mapping to strip additional characters if needed.

**Users without teams**
- Users with no `sys_user_grmember` records get `__teams: []`. The mapping produces an empty `team` array, which is valid.
