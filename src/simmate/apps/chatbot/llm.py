from langchain_core.language_models.chat_models import BaseChatModel

from simmate.config import settings


def get_llm(**kwargs) -> BaseChatModel:
    """
    Connects to your large-language model (llm) using the config in the Simmate settings

    Example settings:
    ``` yaml
    chatbot:
        provider: "Google-GenAI"
        model: "gemini-2.5-flash-lite"
        api_key: a1b2c3d4....
        temperature: 0
    ```
    """

    # we 'pop' off some settings so we use a copy to modify
    llm_config = settings.chatbot.copy()
    provider = llm_config.pop("provider")

    llm_config.pop("sql_uri")  # not needed

    if provider == "Anthropic":
        from langchain_anthropic import ChatAnthropic

        # thinking counts towards this limit, so the client's default is too low
        llm_config.setdefault("max_tokens", 16000)

        return ChatAnthropic(
            **llm_config,
            # typical kwargs:
            # api_key
            # model
            # max_tokens
            # effort
            # (newer Claude models do not accept a temperature)
        )

    elif provider == "OpenAI":
        from langchain_openai import AzureChatOpenAI

        return AzureChatOpenAI(
            **llm_config,
            # typical kwargs:
            # azure_endpoint
            # azure_endpoint
            # azure_deployment
            # model_name
            # openai_api_version
            # openai_api_key
            # temperature
        )

    elif provider == "Google-GenAI":
        from langchain_google_genai import ChatGoogleGenerativeAI

        return ChatGoogleGenerativeAI(
            **llm_config,
            # typical kwargs:
            # google_api_key
            # model
            # temperature
        )

    elif provider == "Ollama":
        # Ollama has an OpenAI-compatible API, so no extra dependency is needed
        from langchain_openai import ChatOpenAI

        # defaults to Ollama's cloud. For a local server, set base_url to
        # "http://localhost:11434/v1" and api_key to any string
        llm_config.setdefault("base_url", "https://ollama.com/v1")

        return ChatOpenAI(
            **llm_config,
            # typical kwargs:
            # base_url
            # api_key
            # model
            # temperature
        )

    else:
        raise Exception(
            f"Unknown llm provider for chatbot: {provider}. "
            "Options are Anthropic, OpenAI, Google-GenAI, and Ollama"
        )
