"""Recognize protected development checks that use the user's standard Node."""
from base64 import b64decode
import json
import re

from ..codec import RecordError, require


_NPM_CHECK = re.compile(
    r'npm(?:\.cmd)?[ \t]+(?:test|run[ \t]+[\w.:-]+|--version)'
    r'(?:[ \t]+--(?:[ \t]+[\w./:@%+=-]+)+)?[ \t]*',
    re.IGNORECASE | re.ASCII,
)
NODE_REQUIRED = 'scoped-git-development-node-required'
INSTALL_GUIDANCE = (
    'A protected npm check requires an official Windows Node.js and npm installation '
    'under Program Files\\nodejs. The bundled Node runs Colvia checks.'
)


def npm_development_command(encoded, maximum):
    if type(encoded) is not str or len(encoded) > (maximum + 2) // 3 * 4:
        return False
    try:
        raw = b64decode(encoded,validate=True)
        if not raw or len(raw) > maximum:
            return False
        return _NPM_CHECK.fullmatch(raw.decode('utf-16-le')) is not None
    except ValueError:
        return False


def verify_project_node(node, shell, run, ps_command, quoted, env):
    """Read the signed image's version while the caller holds that image."""
    from ..release_protected_tools import windows_node_image

    signer_pins = {windows_node_image(arch).signer for arch in ('x64','arm64')}
    source = (
        "$ErrorActionPreference='Stop'; $path=" + quoted(node) + "; "
        "$signature=Get-AuthenticodeSignature -LiteralPath $path; "
        "$file=[Diagnostics.FileVersionInfo]::GetVersionInfo($path); "
        "$name=$null; $leaf=$null; if($signature.SignerCertificate){ "
        "$name=$signature.SignerCertificate.GetNameInfo("
        "[Security.Cryptography.X509Certificates.X509NameType]::SimpleName,$false); "
        "$sha=[Security.Cryptography.SHA256]::Create(); "
        "try{$leaf=[BitConverter]::ToString($sha.ComputeHash($signature.SignerCertificate.RawData))."
        "Replace('-','').ToLowerInvariant()}finally{$sha.Dispose()} }; "
        "[ordered]@{status=$signature.Status.ToString();type=$signature.SignatureType.ToString();"
        "signer=$name;leaf=$leaf;version=@($file.FileMajorPart,$file.FileMinorPart,$file.FileBuildPart)} "
        "| ConvertTo-Json -Compress"
    )
    try:
        result = run(ps_command(shell,source),cwd=shell.parent,env=env,seconds=20,output_limit=4096)
        require(result.code==0 and not result.stderr,NODE_REQUIRED)
        observed = json.loads(result.stdout)
        require(type(observed) is dict and set(observed)=={'status','type','signer','leaf','version'} and
                observed['status']=='Valid' and observed['type']=='Authenticode' and
                observed['signer']=='OpenJS Foundation' and type(observed['leaf']) is str and
                observed['leaf'] in signer_pins,NODE_REQUIRED)
        version = observed['version']
        require(type(version) is list and len(version)==3 and
                all(type(part) is int and 0<=part<=65535 for part in version) and version[0]>0,NODE_REQUIRED)
    except (OSError,ValueError) as error:
        raise RecordError(NODE_REQUIRED) from error
