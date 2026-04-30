# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Development Commands

### Package Installation
```bash
pip install -r ./src/requirements.txt
```

### Testing
Run tests from the project root:
```bash
pytest
```

### Type Checking
Run mypy type checking:
```bash
mypy
```

### Building and Deployment

The project uses **AWS CDK** (not SAM) for infrastructure deployment. Deployment is handled automatically via GitHub Actions.

**Manual CDK Commands:**
1. Install CDK dependencies:
   ```bash
   cd cdk && npm install
   ```

2. Build TypeScript:
   ```bash
   cd cdk && npm run build
   ```

3. Synthesize CloudFormation template:
   ```bash
   cd cdk && npx cdk synth
   ```

4. Deploy to AWS (requires proper AWS credentials):
   ```bash
   cd cdk && npx cdk deploy -c accountId=<ACCOUNT_ID> --app "npx ts-node --prefer-ts-exts ./bin/cdk.ts" --all --require-approval=never
   ```

**Build Dependencies Layer:**
```bash
./build.sh
```

**Automated Deployment:**
- Deployment is automated via GitHub Actions (`.github/workflows/sam-pipeline.yml`)
- Triggers on pushes to `development`, `test`, `main`, and `customer/*` branches
- Each environment deploys to different AWS accounts with proper IAM role assumptions

### Local Development
Run the FastAPI app locally:
```bash
cd src && python app.py
```

## Architecture Overview

This is a **PayIP Customer API** - a FastAPI application deployed as an AWS Lambda function via AWS CDK. The application provides REST endpoints for financial analytics related to Visa and Mastercard payment processing data.

### Core Components

**Application Structure:**
- `src/app.py` - Main FastAPI application with Mangum handler for Lambda
- `src/database.py` - Snowflake database connection management with SQLAlchemy
- `src/models.py` - Pydantic request models for API endpoints
- `src/query_helpers.py` - Shared utilities for database queries and data processing

**Domain Modules:**
- `src/visa/` - Visa-specific endpoints and SQL queries
- `src/mastercard/` - Mastercard-specific endpoints and SQL queries  
- `src/home_page/` - Home page/dashboard endpoints

Each domain module follows the pattern:
- `page_endpoints/` - FastAPI router definitions
- `sql_queries/` - SQL query classes for database operations

**Data Processing:**
- `src/database_data_structures/` - Data structure definitions for Visa/Mastercard
- `src/table_generator.py` - Table/report generation utilities
- `src/DateClient.py` - Date handling utilities
- `src/BillingBenchmark.py` - Billing benchmark calculations

### Database Configuration

The application connects to **Snowflake** using environment-based configuration:
- Local development: Uses environment variables from `.creds` file
- AWS deployment: Retrieves credentials from AWS Parameter Store/Secrets Manager
- Connection pooling configured with SQLAlchemy engine

### Authentication & CORS

- Uses AWS Cognito JWT authentication for API access
- CORS configured for local development and production origins
- API Gateway integration with Lambda authorizer

### Error Handling

Global exception handler logs detailed errors with request context while returning generic 500 responses to clients.

## Key Files

- `cdk/` - AWS CDK infrastructure as code (TypeScript)
  - `lib/CustomerAPIStack.ts` - Main CDK stack definition
  - `lib/Accounts.ts` - Account configuration for different environments
- `.github/workflows/sam-pipeline.yml` - GitHub Actions deployment pipeline
- `pytest.ini` - Pytest configuration 
- `mypy.ini` - MyPy type checking configuration
- `build.sh` - Script to build Lambda layer with dependencies
- `snowflake-iac/` - Snowflake infrastructure automation via Titan