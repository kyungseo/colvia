"""Image qualification from the Windows x64 and ARM64 Claude A trials."""
from ..codec import require
from ..release_protected_tools import SUPPLIES, WINDOWS_X64_NODE_SHA256
from ..scoped_git_records import WINDOWS_EXPANDED_AUDITED_PROFILES


_A_TRIAL_TOOLS = {
    'x64': {
        'agent': '6d4de3f08b06ffd0170c6104500fb70d432dad62316f641cf1fb523c99ac9b17',
        'checker': '453df3b07b00850b0d861af0405003c65a64067c890102c14f1a16eca8716657',
        'mxc': 'cb8f9253a2288bbb5e980d63216068ea3b640ebaf845ba3fccc0d3fe822f7a0d',
    },
    'arm64': {
        'agent': '5cf3682f8c44019dcd419ff0a46e997135b4bcbbb2363805529b4922f37a928d',
        'checker': 'c7225670c3f477778e18c43a55867f7a0d76468221245e5981ab80eb953c8102',
        'mxc': 'e4e5039cd660ac50169dba7eff286dde77f0cac79e93b880679f3a6cee743865',
    },
}


def windows_claude_qualifications():
    result = {}
    for architecture, trial in _A_TRIAL_TOOLS.items():
        pins = dict(trial)
        if architecture == 'x64':
            # Keep the trial's agent and MXC. The checked standalone Node
            # replaced only the sealed checker on native x64.
            pins['checker'] = WINDOWS_X64_NODE_SHA256
        key = ('windows', architecture, 'claude-code')
        supply = SUPPLIES[(*key, False)]
        images = {(package.name, image.path): image.sha256
                  for package in supply.packages for image in package.images}
        require({role: images[package,path] for role, package, path in supply.roles} == pins,
                'protected-tool-release-pins-changed')
        result[key] = WINDOWS_EXPANDED_AUDITED_PROFILES[architecture], dict(pins)
    return result
