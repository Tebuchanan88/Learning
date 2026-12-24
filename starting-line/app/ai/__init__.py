"""The Claude layer.

    llm.py       the one wrapper: LLM (interface), ClaudeLLM (real), get_llm, LLMError
    fake.py      FakeLLM: schema-valid output built from the supplied material, no network
    schemas.py   what each job asks the model to return
    prompts.py   the instructions and how the material is laid out for the model
    validate.py  the checks on what the model returned (pure functions)
    reading.py   job 1 (read a source, in the background) and what follows it
    jobs.py      jobs 2 to 5: disagreements, questions, a request, ask
    distill.py   jobs 6 and 7: direction and roadmap

Nothing the model returns is stored before validate.py or grounding.py has
checked it against the material it was given.
"""
