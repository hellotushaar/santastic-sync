# Deployment and Hosting

## 1. Hackathon AWS deployment target

Selected AWS components: - AWS Amplify: frontend hosting. - Amazon
Cognito: authentication. - Amazon API Gateway: API entry. - AWS Lambda:
FastAPI backend execution. - Amazon DynamoDB: persistence. - AWS SAM:
infrastructure as code.

The project brief highlights Amplify, Cognito, Lambda, and DynamoDB.
This architecture plans to use all four. API Gateway and SAM are
supporting choices.

## 2. Deployment topology

``` mermaid
flowchart TD
    Browser --> Amplify[Amplify-hosted React app]
    Browser --> Cognito[Amazon Cognito]
    Amplify --> APIGW[API Gateway]
    Cognito -. verified JWT .-> APIGW
    APIGW --> Lambda[Lambda - FastAPI]
    Lambda --> DynamoDB[(DynamoDB)]
```

## 3. AWS SAM

Use SAM templates to define: - Lambda function and runtime. - API
Gateway route integration. - DynamoDB tables and indexes after schema is
selected. - IAM roles with least-privilege policies. - Cognito
integration/configuration if managed through SAM. - Environment
variables and deployment parameters. - Logs/metrics with redaction.

Keep separate configuration for local/dev/demo/prod environments if the
project reaches that stage.

## 4. Lambda and FastAPI

-   FastAPI must run locally independently of Lambda.
-   Package the app with an ASGI-to-Lambda adapter such as Mangum only
    after compatibility is tested.
-   Keep solver dependencies compatible with the selected Lambda runtime
    and deployment package limits.
-   Do not put solver computation in a browser.
-   Consider bounded execution and explicit timeout/job failure handling if
    solver time is limited.

## 5. AWS cost and one-year availability warning

A free AWS account is not a one-year hosting guarantee.

Official AWS documentation checked on **2026-12-17** states: - New AWS
customers receive USD 100 in credits and may earn up to another USD 100
through activities. - The new Free account plan ends after six months or
when credits are exhausted, whichever comes first. - When the Free
account plan ends, the account closes automatically. AWS retains content
for 90 days; the account must be upgraded to a Paid plan within that
period to maintain access. - The Free Tier service list includes
Amplify, Cognito, API Gateway, Lambda, and DynamoDB for the new AWS
experience, but this does not mean every operation is unlimited or
zero-cost. - Some services/features,
including multi-Region/cross-Region capabilities in the new experience,
are not supported.

Sources: - [AWS Free Tier overview](https://aws.amazon.com/free/) - [AWS
Free account and Paid plan
comparison](https://docs.aws.amazon.com/awsaccountbilling/latest/aboutv2/free-tier-plans.html) -
[Supported services for new AWS Free Tier
accounts](https://docs.aws.amazon.com/accounts/latest/reference/supported-services-sign-up-new.html)

Therefore: - Use AWS for the hackathon deployment and demonstration. -
Do not promise that the app will remain online for one year solely
because it was deployed under the Free account plan. - Before the Free
account plan expires or credits are exhausted, either move to another
AWS account or migrate to a portable server-hosted architecture
elsewhere. Select the actual migration path when needed. - Keep regular
exports/backups and test restoration; decide the backup cadence during
deployment planning. - Create budget alerts and monitor usage. - Avoid
expensive services and multi-region architecture in the MVP.

## 6. Portability plan

  Component           AWS deployment           Portable alternative direction
  ------------------- ------------------------ -------------------------------------
  Frontend            Amplify                  Static hosting provider
  Backend             Lambda + API Gateway     Dockerized FastAPI on another host
  Authentication      Cognito                  OIDC-compatible identity provider
  Database            DynamoDB                 PostgreSQL via a repository adapter
  Assignment engine   Python module            Same Python package

Portability requires implementation work. It is not achieved merely by
writing an adapter interface. In particular, database schema/data
migration, identity migration, secrets, backups, and operational
monitoring must be tested.

## 7. Region and international users

The product is intended for international groups. That does not require
multi-region deployment for the MVP. The AWS region must be in Asia;
select the exact region at deployment based on service availability,
latency, cost, and data-residency requirements.

Do not assume that international participants imply the app must
replicate personal data across regions.

## 8. Operational checklist

Before public demo: - Confirm all AWS resources are in the intended
account/region. - Confirm IAM least privilege. - Confirm Cognito token
validation. - Confirm API Gateway routes and CORS. - Confirm Lambda
environment variables and secrets. - Confirm DynamoDB access patterns
and billing mode. - Confirm logs do not contain private data. - Confirm
cost budget/alerts. - Confirm teardown instructions for temporary
resources. - Confirm frontend and API URLs work from a signed-out
browser.
