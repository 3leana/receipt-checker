"""Entry point for AWS Lambda. Mangum translates a Lambda Function URL request into a normal
web request for the FastAPI app, and the reply back again. Nothing else in the app changes.

In the Lambda console, set the handler to:  lambda_handler.handler
"""
from mangum import Mangum

from app import app

# lifespan="off": the app has no startup or shutdown steps.
handler = Mangum(app, lifespan="off")