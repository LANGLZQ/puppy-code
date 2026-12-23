"""小狗编程 puppy-code。"""
from .core import Workspace, LLMConfig, Proposal, VERSION, load_config, save_config
from .team import Team, TeamRun, TeamTask, review_proposal

__all__ = ["Workspace", "LLMConfig", "Proposal", "VERSION", "load_config", "save_config",
           "Team", "TeamRun", "TeamTask", "review_proposal"]
__version__ = VERSION
