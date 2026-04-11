# ServiceNow Team Sync

Sync ServiceNow users and their group memberships to [Port](https://getport.io) as team associations.

This script:

- Fetches all **groups** from `sys_user_group` and creates corresponding Port **Team** (`_team`) and **servicenowGroup** entities.
- Fetches all **memberships** from `sys_user_grmember` and builds a user-to-groups lookup.
- Fetches all **users** from `sys_user`, enriches each with their team memberships, and upserts **servicenowUser** entities with team ownership in Port.

## Prerequisites

- Python 3.12+
- [Poetry](https://python-poetry.org/) for dependency management
- A ServiceNow instance with API access (basic auth)
- Port credentials (`CLIENT_ID` and `CLIENT_SECRET`)

## Port setup

### Blueprints

The script automatically creates the required blueprints if they don't already exist:

<details>
<summary><b>servicenowGroup</b></summary>

```json
{
  "identifier": "servicenowGroup",
  "title": "ServiceNow Group",
  "icon": "Service",
  "schema": {
    "properties": {
      "description": { "title": "Description", "type": "string" },
      "isActive": { "title": "Is Active", "type": "boolean" },
      "createdOn": { "title": "Created On", "type": "string", "format": "date-time" },
      "createdBy": { "title": "Created By", "type": "string" }
    }
  }
}
```

</details>

<details>
<summary><b>servicenowUser</b></summary>

```json
{
  "identifier": "servicenowUser",
  "title": "ServiceNow User",
  "icon": "User",
  "ownership": { "type": "Direct" },
  "teamInheritance": { "path": "team" },
  "schema": {
    "properties": {
      "email": { "title": "Email", "type": "string", "format": "email" },
      "userName": { "title": "Username", "type": "string" },
      "active": { "title": "Active", "type": "boolean" }
    }
  }
}
```

</details>

The `servicenowUser` blueprint is configured with `ownership.type: Direct` so that each user entity can own Port teams. Team names are derived from `sys_user_group.name` with spaces replaced by underscores.

## Configuration

All configuration is provided via command-line arguments or environment variables. CLI arguments take precedence over environment variables.

| Argument | Environment Variable | Required | Description |
|---|---|---|---|
| `--servicenow-url` | `SERVICENOW_URL` | Yes | ServiceNow instance URL |
| `--servicenow-username` | `SERVICENOW_USERNAME` | Yes | ServiceNow username |
| `--servicenow-password` | `SERVICENOW_PASSWORD` | Yes | ServiceNow password |
| `--port-client-id` | `PORT_CLIENT_ID` | Yes | Port client ID |
| `--port-client-secret` | `PORT_CLIENT_SECRET` | Yes | Port client secret |
| `--port-base-url` | `PORT_BASE_URL` | No | Port API URL (default: `https://api.getport.io/v1`) |
| `--log-level` | `LOG_LEVEL` | No | Log level: DEBUG, INFO, WARNING, ERROR (default: INFO) |

## Installation

### GitHub Actions (recommended)

1. Fork or copy this repository.

2. Add the following secrets to your GitHub repository (**Settings > Secrets and variables > Actions**):
   - `SERVICENOW_URL`
   - `SERVICENOW_USERNAME`
   - `SERVICENOW_PASSWORD`
   - `PORT_CLIENT_ID`
   - `PORT_CLIENT_SECRET`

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

2. Install dependencies:

   ```bash
   pip install poetry
   make install
   ```

3. Set environment variables:

   ```bash
   export SERVICENOW_URL="https://your-instance.service-now.com"
   export SERVICENOW_USERNAME="admin"
   export SERVICENOW_PASSWORD="your-password"
   export PORT_CLIENT_ID="your-port-client-id"
   export PORT_CLIENT_SECRET="your-port-client-secret"
   ```

4. Run the sync:

   ```bash
   make run
   ```

   Or directly with arguments:

   ```bash
   python main.py \
     --servicenow-url https://your-instance.service-now.com \
     --servicenow-username admin \
     --servicenow-password your-password \
     --port-client-id your-port-client-id \
     --port-client-secret your-port-client-secret
   ```

## How it works

1. **Sanity check** - Verifies connectivity to the ServiceNow instance.
2. **Blueprint setup** - Ensures `servicenowGroup` and `servicenowUser` blueprints exist in Port (creates them if missing).
3. **Group sync** - Fetches all records from `sys_user_group`, upserts each as both a `_team` entity (for Port team ownership) and a `servicenowGroup` entity (for catalog visibility).
4. **Membership fetch** - Paginates through `sys_user_grmember` to build an in-memory lookup of `user_sys_id -> [group_names]`.
5. **User sync** - Fetches all records from `sys_user`, attaches the team list from the membership lookup, and upserts each as a `servicenowUser` entity with the `team` field populated.

### Data flow

```
ServiceNow                          Port
-----------                          ----
sys_user_group  ------>  _team entities (for ownership)
                ------>  servicenowGroup entities

sys_user_grmember  --+
                     |-->  membership lookup (in-memory)
sys_user  -----------+-->  servicenowUser entities (with team field)
```

### Identifier handling

Port entity identifiers cannot contain spaces or special characters. Group names are sanitized by replacing spaces with underscores and stripping non-alphanumeric characters (except `-`, `_`, `.`).

## Troubleshooting

**"401 Unauthorized" from ServiceNow**
- Verify your username and password are correct.
- Ensure the user has access to the Table API (`/api/now/table`).

**"422" errors when upserting users**
- Users with invalid email formats will fail validation. Check the `email` property on the `servicenowUser` blueprint - set it to non-required or remove the `format: email` constraint if your data contains placeholder emails.

**Some teams not created**
- Group names containing characters like `>`, `$`, or other special characters are sanitized. Check the logs for warnings on failed upserts.
