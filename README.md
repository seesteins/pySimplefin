# Pysimplefin

A library to simplify the interaction with a simplefin server in python. It is built to allow for the syncing of a local database with a remote simplefin server. This project has no affiliation with the SimpleFin project.

## Usage

You'll need to create a simplefin account. The cost is currently $1.50 per month. This can be done here <https://beta-bridge.simplefin.org/>.

### Access simplefin with a claim token

Go to your simplefin user page and generate a new claim token

```python
from pysimplefin import DefaultAuth, SimpleFinClient

auth = DefaultAuth.claim_token("your_token") # This returns a auth object that can be used to generate a client
print(auth.url) # make sure to save this url. A claim token can only be used once.
# Get a client to access data.
client = SimpleFinClient(auth)
# Get your transaction data. Will return a list of pydantic account models.
client.get_data(start_date=datetime.now()-timedelta(days=90), end_date=datetime.now(), pending=True)
```

### Example Usage with a URL

Prior to doing this you'll need to setup connections to a bank or credit card.

```python
from pysimplefin import DefaultAuth, SimpleFinclient, DatabaseManager

# pass the url generated from your claim token to the DefaultAuth
auth = DefaultAuth.from_url("https://user:pass@example_simpfin.tld/path")

# get client and data same as above
client = SimpleFinClient(auth)
data = client.get_data(start_date=datetime.now()-timedelta(days=90), end_date=datetime.now(), pending=True)

# Sync data with a database
database = DatabaseManager() # Initialize a Database Manager
database.sync(data) # Sync the data with the database.
```

## Scheduled Docker worker

`docker/docker-compose.yml` runs one worker at **05:00 UTC**: sync the last 30
days from SimpleFIN, export monthly CSVs, then copy them to WebDAV. A worker
starting after 05:00 attempts today's job if it hasn't already started; it does
not replay earlier days. Keep `docker/.env` (including `RCLONE_REMOTE_PATH`),
`docker/data`, and the existing `traefik` network on migration. When you deploy,
remove the old Compose orphans so Ofelia is not left running.

Uploads get up to three attempts, six minutes per attempt and 30 seconds between
attempts. Failure is logged (`docker compose logs worker`); if there is no
successful publish for the due day by 05:30 UTC, the worker is `unhealthy` in
`docker compose ps`. Run these commands from `docker/`. To recover a completed
export after fixing WebDAV, run:

```sh
docker compose exec worker /app/.venv/bin/python worker.py retry-upload
```

This copies the saved CSVs without querying SimpleFIN or exporting again. A new
daily job supersedes the previous job's pending state.
