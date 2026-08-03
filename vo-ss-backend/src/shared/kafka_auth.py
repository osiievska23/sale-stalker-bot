from __future__ import annotations

from shared.config import settings


class MSKTokenProvider:
    """OAUTHBEARER token provider for aiokafka against MSK Serverless (IAM auth).

    Only imports aws_msk_iam_sasl_signer when actually used, so local dev
    (KAFKA_SECURITY_PROTOCOL=PLAINTEXT, the default) never needs that dependency
    installed or a real AWS region/credentials configured.
    """

    async def token(self) -> str:
        from aws_msk_iam_sasl_signer import MSKAuthTokenProvider

        token, _ = MSKAuthTokenProvider.generate_auth_token(settings.AWS_DEFAULT_REGION)
        return token


def kafka_client_kwargs() -> dict:
    """Extra kwargs to pass to AIOKafkaProducer/AIOKafkaConsumer for the configured auth mode."""
    if settings.KAFKA_SECURITY_PROTOCOL == "AWS_MSK_IAM":
        return {
            "security_protocol": "SASL_SSL",
            "sasl_mechanism": "OAUTHBEARER",
            "sasl_oauth_token_provider": MSKTokenProvider(),
        }
    return {}
