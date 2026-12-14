"""Fixed document names shared by the bundle builder and verified guide reader."""
TOPIC_NAMES = ("plan", "work", "revision", "recovery", "git", "management", "execution")
GUIDE_FILES = {None: "SKILL.md", **{topic: topic + ".md" for topic in TOPIC_NAMES}}
LOCAL_REMOVAL_GUIDE = "local-removal"
LOCAL_REMOVAL_SCRIPTS = {"macos": "local-removal.pl", "windows": "local-removal.ps1"}
