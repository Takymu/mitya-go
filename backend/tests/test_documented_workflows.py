from pathlib import Path

import pytest


ROOT = Path(__file__).parents[2]


@pytest.mark.parametrize(
    ("workflow", "handlers"),
    [
        ("Рейтинг по отзывам о выполненной работе", ("execution-facts.complete", "execution-facts.feedback")),
        ("Переменная длительность по сложности объекта", ("duration-variable.set-factors", "kernel.compute")),
        ("Отмена ручного переноса", ("kernel.undo",)),
    ],
)
def test_current_demo_table_names_the_kernel_handlers(workflow, handlers):
    document = (ROOT / "docs/stage2-implementation.md").read_text()
    row = next(line for line in document.splitlines() if line.startswith(f"| {workflow} |"))
    current_interface = row.split("|")[3]

    for handler in handlers:
        assert f"`{handler}`" in current_interface
    assert "прежн" not in current_interface
