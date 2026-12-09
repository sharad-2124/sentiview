# Deploying Sentiview on Azure Functions

```
Chrome extension ──HTTPS──▶ Function App ─┬─ POST /jobs        start / join an analysis
                                           ├─ GET  /jobs/{id}   progress + result
                                           ├─ queue worker      runs the analysis
                                           └─ daily timer       deletes data older than 30 days
                           Storage account: queue "sentiview-jobs" + table "sentiview"
```
Serverless instances are stateless, so job state, the result cache and rate-limit counters live in
**Table Storage**; the analysis runs in a **queue-triggered** function. No Docker is needed - Azure
Functions runs your Python code directly (use a container only if you later want custom system packages).

## 0. Prerequisites
* Azure CLI (`az login`) and an Azure subscription (Flex Consumption may not be offered on free-trial
  subscriptions - if `az functionapp create` rejects it, use another plan from the Azure docs).
* Your existing Azure OpenAI deployment and YouTube Data API key.

## 1. Create the resources
```bash
RG=sentiview-rg; LOC=centralindia; ST=sentiviewstore$RANDOM; APP=sentiview-api-$RANDOM
az group create -n $RG -l $LOC
az storage account create -n $ST -g $RG -l $LOC --sku Standard_LRS --allow-blob-public-access false

# check the region supports Flex Consumption:  az functionapp list-flexconsumption-locations -o table
az functionapp create -g $RG -n $APP --storage-account $ST \
  --flexconsumption-location $LOC --runtime python --runtime-version 3.11
```
(The queue and table are created automatically on first use.)

## 2. Configure secrets and limits
Prefer Key Vault references for the keys; plain app settings work too:
```bash
az functionapp config appsettings set -g $RG -n $APP --settings \
  AZURE_OPENAI_ENDPOINT="https://<your-resource>.openai.azure.com/" \
  AZURE_OPENAI_API_KEY="<key>" \
  AZURE_OPENAI_API_VERSION="2025-04-01-preview" \
  AZURE_OPENAI_MODEL_DEPLOYMENT_NAME="<deployment>" \
  YOUTUBE_API_KEY="<key>" \
  CLIENT_HOURLY_LIMIT=10 \
  GLOBAL_DAILY_LIMIT=500
```
* `CLIENT_HOURLY_LIMIT` - analyses per install per hour. `GLOBAL_DAILY_LIMIT` - analyses per day across
  everyone (your cost ceiling: ~35-40K tokens each; cached videos are free and don't count).
* Optional: `AZURE_OPENAI_REVIEW_DEPLOYMENT_NAME`, `SENTIVIEW_BATCH_SIZE`, `SENTIVIEW_MAX_WORKERS`.
* **Also create an Azure budget alert** (Cost Management) on the OpenAI resource - the app limits are a
  guard, the budget alert is your safety net.

## 3. Deploy
```bash
# from the project root (.funcignore keeps the extension, tests and eval out of the package)
zip -r app.zip . -x "myenv/*" ".git/*" "extension/*" "eval/*" "tests/*" "dist/*" "data/*" "config.env" "local.settings.json" "__pycache__/*" "*/__pycache__/*"
az functionapp deployment source config-zip -g $RG -n $APP --src app.zip --build-remote true
# (alternative with Core Tools:  func azure functionapp publish $APP)
```
Then check it: `curl https://$APP.azurewebsites.net/health` -> `{"ok": true}`.

Start an analysis end-to-end:
```bash
JOB=$(curl -s -X POST "https://$APP.azurewebsites.net/jobs?url=https://www.youtube.com/watch?v=VIDEO_ID" | python3 -c "import sys,json;print(json.load(sys.stdin)['job_id'])")
curl -s https://$APP.azurewebsites.net/jobs/$JOB
```

## 4. Build the extension for the store
```bash
python scripts/package_extension.py --api-url https://$APP.azurewebsites.net --version 1.0.1
# -> dist/sentiview-extension-1.0.1.zip   (upload to the Chrome Web Store dashboard)
```
The source in `extension/` keeps pointing at `localhost` for development.
To test the production build locally: Load unpacked from the unzipped `dist` contents.

## 5. Run everything locally (optional, no Azure account needed)
```bash
# terminal 1 - storage emulator
npm i -g azurite && azurite
# terminal 2 - Functions host (needs Azure Functions Core Tools v4)
cp local.settings.sample.json local.settings.json    # fill in the keys (file is git-ignored)
pip install -r requirements.txt
func start                                            # http://localhost:7071
```
Simplest dev loop remains the FastAPI server: `pip install -r requirements-local.txt && uvicorn server:app --port 8000`.

## Tests
```bash
python -m unittest tests.test_backend -v                 # in-memory store
AZURITE=1 python -m unittest tests.test_backend -v       # also real Table Storage code (azurite running)
```

## Known limits / next steps
* Rate limiting is per anonymous install id (a random id the extension generates) plus a global daily
  cap. It stops casual abuse and bounds cost; it is not authentication. Add Azure API Management or
  Entra ID auth if you need real accounts.
* The YouTube API terms limit how long API data may be stored; the daily timer purges everything older
  than 30 days. Re-read the terms before changing that.
* Results are an estimate on the top ~300 comments by relevance.
