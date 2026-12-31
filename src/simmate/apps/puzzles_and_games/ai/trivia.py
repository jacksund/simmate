import json
import random

from simmate.apps.chatbot.utils import ask_llm

TOPICS = [
    "history of chemistry",
    "the periodic table",
    "organic chemistry",
    "materials science",
    "physics",
    "astronomy",
    "biochemistry",
    "geology and minerals",
    "chemistry in everyday life",
    "famous experiments",
    "laboratory techniques",
    "energy and batteries",
    "medicine and pharmaceuticals",
    "food science",
]

WRITE_INSTRUCTIONS = """
Write 8 multiple-choice trivia questions for a daily science game played by
chemists and materials scientists. Cover these topics: {topics}.

- Only use well-established facts that will not change over time.
- Each question must have exactly one correct answer. The wrong answers must be
  believable but clearly wrong to an expert.
- Mix easy, medium, and hard questions, and keep each one under 200 characters.
- Explain the answer in one or two interesting sentences.
- Do not repeat any of these recent questions: {recent}
"""

QUESTIONS_SCHEMA = {
    "title": "trivia_questions",
    "description": "Multiple-choice questions for a trivia game.",
    "type": "object",
    "properties": {
        "questions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "question": {"type": "string"},
                    "correct_answer": {"type": "string"},
                    "wrong_answers": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Exactly three wrong answers.",
                    },
                    "explanation": {"type": "string"},
                },
                "required": [
                    "question",
                    "correct_answer",
                    "wrong_answers",
                    "explanation",
                ],
            },
        }
    },
    "required": ["questions"],
}

CHECK_INSTRUCTIONS = """
Answer each of these multiple-choice questions. Give the index of the correct
option (starting from 0). Give -1 if a question is unclear, or if it does not
have exactly one correct option.

{questions}
"""

CHECK_SCHEMA = {
    "title": "trivia_answers",
    "description": "The answer to each question, in the order they were given.",
    "type": "object",
    "properties": {
        "answers": {
            "type": "array",
            "items": {"type": "integer"},
            "description": "One option index per question, or -1 for bad questions.",
        }
    },
    "required": ["answers"],
}

NQUESTIONS = 5


def write_trivia(recent: list[str]) -> tuple[dict, dict]:
    """
    Has the llm write a set of trivia questions. The llm then answers them
    without seeing the answer key, and any question it disagrees on is dropped.

    Args:
        recent: The questions of recent puzzles, which should not be repeated.

    Returns:
        The content and solution of a "Daily Trivia" puzzle.

    Raises:
        ValueError: if the llm's response can't be used.
    """
    response = ask_llm(
        WRITE_INSTRUCTIONS.format(
            topics=", ".join(random.sample(TOPICS, 4)),
            recent=json.dumps(recent),
        ),
        QUESTIONS_SCHEMA,
    )

    questions, answers = [], []
    for entry in response["questions"]:
        options = [entry["correct_answer"], *entry["wrong_answers"]]
        if len(options) != 4 or len({o.strip().lower() for o in options}) != 4:
            continue
        random.shuffle(options)
        questions.append({"question": entry["question"], "options": options})
        answers.append(
            {
                "index": options.index(entry["correct_answer"]),
                "explanation": entry["explanation"],
            }
        )

    check = ask_llm(
        CHECK_INSTRUCTIONS.format(questions=json.dumps(questions, indent=2)),
        CHECK_SCHEMA,
    )["answers"]
    if len(check) != len(questions):
        raise ValueError("The fact-check did not cover every question")
    passed = [
        (question, answer)
        for question, answer, index in zip(questions, answers, check)
        if answer["index"] == index
    ][:NQUESTIONS]
    if len(passed) < NQUESTIONS:
        raise ValueError(f"Only {len(passed)} questions passed the fact-check")

    questions, answers = zip(*passed)
    return {"questions": list(questions)}, {"answers": list(answers)}
