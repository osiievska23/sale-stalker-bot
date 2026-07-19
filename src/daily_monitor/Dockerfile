FROM public.ecr.aws/lambda/python:3.12

RUN pip install --no-cache-dir httpx[http2] playwright price-parser tenacity \
    aws-lambda-powertools python-ulid pydantic pydantic-settings boto3

RUN playwright install chromium
RUN playwright install-deps chromium

COPY src/shared ${LAMBDA_TASK_ROOT}/shared
COPY src/daily_monitor ${LAMBDA_TASK_ROOT}

CMD ["handler.lambda_handler"]
