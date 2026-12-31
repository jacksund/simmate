def ask_llm(prompt: str, schema: dict) -> dict:
    """
    Sends a prompt to the llm and gives its response in the format of the schema.
    """
    # local import because langchain is an optional dependency (the `chatbot` extra)
    from simmate.apps.chatbot.llm import get_llm

    # json_schema is set because some clients (e.g. Anthropic) otherwise force a
    # tool call, which newer Claude models reject
    llm = get_llm().with_structured_output(schema, method="json_schema")
    return llm.invoke(prompt)
