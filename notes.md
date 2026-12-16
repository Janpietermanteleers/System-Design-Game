Om automatisch in CI ervoor te zorgen dat verschillende delen van de code elkaar niet zomaar aanspreke,/importeren.

# pyproject.toml
[tool.importlinter]
root_package = "system_design_game"

[[tool.importlinter.contracts]]
name = "Contexts are independent"
type = "independence"
modules = [
    "system_design_game.challenges",
    "system_design_game.designs",
    "system_design_game.evaluation",
]

([[tool.importlinter.contracts]]
name = "Bounded contexts are independent"
type = "independence"
modules = [
    "system_design_game.challenges",
    "system_design_game.designs",
    "system_design_game.evaluation",
]

[[tool.importlinter.contracts]]
name = "Domain layers stay pure"
type = "forbidden"
source_modules = [
    "system_design_game.challenges.domain",
    "system_design_game.designs.domain",
    "system_design_game.evaluation.domain",
]
forbidden_modules = ["fastapi", "pandas", "requests"])

Running uv run lint-imports
