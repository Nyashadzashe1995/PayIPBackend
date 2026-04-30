# PayIP Customer API

## Description

This is the repo/code which creates and deploys the Customer API interface which we maintain behind a LambdaAPI client.

To run this code first install the requirements in the requirements.txt file located in the `scr/` directory.

## Package Installation
`pip install -r ./src/requirements.txt`

## Testing

To run the tests before making changes go to the root of the project and run `pytest`.

## Deploying

To deploy you need to build first.

1. `sam build`
2. `sam deploy --region eu-west-1 --stack-name CustomerAPI --s3-bucket sam-deploy-payip --capabilities CAPABILITY_IAM`