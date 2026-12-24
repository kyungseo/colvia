"""Byte-preserving body descriptors and bounded streaming ingestion.

Staging is not submission. An application publishes the descriptor only with its
validated result and expected Work/workspace heads. Abandoned bytes are retained
until a separate repair proves their imports inactive and unreferenced.
"""
from __future__ import annotations
from codecs import getincrementaldecoder
import hashlib
import re
from typing import BinaryIO, Callable, Iterator, Protocol

from .codec import (CHUNK_LIMIT, Edge, ObjectRef, canonical_bytes, decode_envelope,
                    encode_envelope, object_ref, require, validate_schema, verify_object)

BODY_LIMIT = 256 * 1024 * 1024
SUBMISSION_LIMIT = 1024 * 1024 * 1024
BATCH_BYTES = 4 * 1024 * 1024
BATCH_COUNT = 64


class ChunkStager(Protocol):
    def stage(self, import_id: str, objects: list[tuple[ObjectRef,bytes]]) -> None: ...


def _chunks(stream: BinaryIO) -> Iterator[bytes]:
    buffer=bytearray()
    while True:
        wanted=CHUNK_LIMIT-len(buffer)
        raw=stream.read(wanted)
        require(type(raw) is bytes and len(raw)<=wanted,'invalid-body-stream')
        if not raw:
            if buffer: yield bytes(buffer)
            return
        buffer.extend(raw)
        if len(buffer)==CHUNK_LIMIT:
            yield bytes(buffer)
            buffer.clear()


def ingest_body(stream: BinaryIO, stager: ChunkStager, import_id: str,
                *, expected_size: int|None=None, expected_sha256: str|None=None) -> tuple[ObjectRef,bytes]:
    if expected_size is not None:
        require(type(expected_size) is int and 0<=expected_size<=BODY_LIMIT,'body-size-limit')
    refs=[]; batch=[]; batch_size=0; total=0; digest=hashlib.sha256()
    for raw in _chunks(stream):
        total+=len(raw); require(total<=BODY_LIMIT,'body-size-limit')
        digest.update(raw); ref=object_ref('body.chunk',1,raw)
        refs.append(ref)
        if batch and (batch_size+len(raw)>BATCH_BYTES or len(batch)>=BATCH_COUNT):
            stager.stage(import_id,batch); batch=[]; batch_size=0
        batch.append((ref,raw)); batch_size+=len(raw)
    actual=digest.hexdigest()
    require(expected_size is None or total==expected_size,'body-observation-changed')
    require(expected_sha256 is None or actual==expected_sha256,'body-observation-changed')
    if batch: stager.stage(import_id,batch)
    return encode_envelope('body.complete',1,
        dict(size=total,sha256=actual,links={'chunks':list(range(len(refs)))}),
        tuple(Edge('integrity',ref) for ref in refs))


def descriptor(ref: ObjectRef, raw: bytes):
    obj=decode_envelope(ref,raw)
    def check(p):
        require(set(p)=={'size','sha256','links'} and type(p['size']) is int and
                0<=p['size']<=BODY_LIMIT and type(p['sha256']) is str and len(p['sha256'])==64 and
                all(c in '0123456789abcdef' for c in p['sha256']) and
                p['links']['chunks']==list(range(len(obj.edges))),'invalid-body-descriptor')
    validate_schema(obj,kind='body.complete',version=1,fields={'chunks':'integrity'},validate_payload=check)
    length=obj.payload['size']
    count=(length+CHUNK_LIMIT-1)//CHUNK_LIMIT
    require(len(obj.edges)==count,'body-chunk-count')
    for index,edge in enumerate(obj.edges):
        require(edge.ref.kind=='body.chunk' and edge.ref.version==1 and
                edge.ref.byte_length==min(CHUNK_LIMIT,length-index*CHUNK_LIMIT),'body-chunk-shape')
    return obj


def body_bytes(ref: ObjectRef, load: Callable[[ObjectRef],bytes]) -> Iterator[bytes]:
    """Completion verifies the whole body; consumers must exhaust before claiming success."""
    obj=descriptor(ref,load(ref)); digest=hashlib.sha256(); total=0
    for edge in obj.edges:
        raw=load(edge.ref); verify_object(edge.ref,raw)
        total+=len(raw); digest.update(raw)
        yield raw
    require(total==obj.payload['size'] and digest.hexdigest()==obj.payload['sha256'],'body-identity-mismatch')


def validate_body(ref: ObjectRef, load: Callable[[ObjectRef],bytes]) -> None:
    verify_body = getattr(load, 'verify_body', None)
    if verify_body is not None and verify_body(ref) is True:
        return
    for _ in body_bytes(ref,load): pass


TEXT_PAGE_BYTES = 64 * 1024
_TEXT_CURSOR = re.compile(r'([0-9a-f]{64}):([1-9][0-9]{0,8})')


def reviewed_text_page(ref, load, *, selection, cursor=None):
    """Return a UTF-8 page only after checking the exact stored body end to end."""
    error = 'reviewed-text-selection-changed'
    if ref is None:
        require(cursor is None,error)
        return {'exists':False}
    info = descriptor(ref,load(ref)).payload
    size = info['size']
    binding = hashlib.sha256(canonical_bytes([*selection,ref.sha256])).hexdigest()
    offset = 0
    if cursor is not None:
        match = _TEXT_CURSOR.fullmatch(cursor) if type(cursor) is str and len(cursor)<=74 else None
        require(match is not None and match[1]==binding,error)
        offset = int(match[2])
        require(size > TEXT_PAGE_BYTES and offset < size,error)
    limit = min(size,offset+TEXT_PAGE_BYTES)
    decoder = getincrementaldecoder('utf-8')()
    text = True
    page = bytearray()
    position = 0
    for chunk in body_bytes(ref,load):
        if text:
            try:
                decoder.decode(chunk,final=False)
                text = b'\0' not in chunk
            except UnicodeError:
                text = False
        end = position+len(chunk)
        if text and position<=limit and end>offset:
            page.extend(chunk[max(0,offset-position):limit-position+1])
        position = end
    if text:
        try:
            decoder.decode(b'',final=True)
        except UnicodeError:
            text = False
    result = dict(exists=True,size=size,sha256=info['sha256'],text=None,display='binary')
    if not text:
        require(cursor is None,error)
        return result
    require(not page or page[0]&0xc0 != 0x80,error)
    cut = limit-offset
    while cut < len(page) and page[cut]&0xc0 == 0x80:
        cut -= 1
    result.update(text=page[:cut].decode('utf-8'),display='text')
    if size>TEXT_PAGE_BYTES:
        end = offset+cut
        require(offset < end <=size,error)
        result.update(offset=offset,end=end,next=f'{binding}:{end}' if end<size else None)
    return result


def submission_size(sizes: list[int]) -> int:
    total=0
    for size in sizes:
        require(type(size) is int and 0<=size<=BODY_LIMIT,'body-size-limit')
        total+=size
        require(total<=SUBMISSION_LIMIT,'submission-body-limit')
    return total
