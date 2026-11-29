import unittest
from contextvars import copy_context
from dataclasses import replace
from unittest.mock import Mock, patch

from colvia import cli, maps
from colvia.codec import RecordError, object_ref


class CommandMapReadsTests(unittest.TestCase):
    def setUp(self):
        self.value = object_ref('body.chunk', 1, b'value')
        tree = maps.build_map([('one', self.value), ('two', self.value)])
        self.ref, self.raw = dict(tree.objects).popitem()
        self.args = (self.ref, self.raw, ())

    def test_reload_limits_and_defensive_copy(self):
        load = Mock(return_value=self.raw)
        with maps.command_map_reads(), patch.object(maps, '_parse_node', wraps=maps._parse_node) as parse:
            self.assertEqual(len(maps.read_map(self.ref, load)), 2)
            maps._node(*self.args)[1].clear()
            self.assertEqual(len(maps._node(*self.args)[1]), 2)
            with self.assertRaisesRegex(RecordError, 'map-entry-limit'):
                maps.read_map(self.ref, load, entry_limit=1)
            with patch.object(maps, 'MAP_BYTES_LIMIT', 1), self.assertRaisesRegex(RecordError, 'map-read-limit'):
                maps.read_map(self.ref, load)
            load.side_effect = OSError('source unavailable')
            with self.assertRaises(OSError):
                maps.read_map(self.ref, load)
            self.assertEqual((load.call_count, parse.call_count), (4, 1))

    def test_exact_inputs_and_uncached_failures(self):
        wrong = ((maps._hash('one')[0] + 1) % 16,)
        with maps.command_map_reads(), patch.object(maps, '_parse_node', wraps=maps._parse_node) as parse:
            maps._node(*self.args)
            for args in [(self.ref, self.raw + b' ', ()), (maps.build_map([]).root, self.raw, ()),
                         (self.ref, self.raw, wrong)]:
                for _ in range(2):
                    with self.assertRaises(RecordError):
                        maps._node(*args)
            self.assertEqual(parse.call_count, 7)

    def test_ref_metadata_and_unhashable_prefix_preserve_refusal(self):
        with maps.command_map_reads():
            maps._node(*self.args)
            for ref, prefix, code in [
                (replace(self.ref, version=2), (), 'unknown-required-map-kind'),
                (replace(self.ref, kind='map.branch'), (), 'object-identity-mismatch'),
                (replace(self.ref, byte_length=len(self.raw) + 1), (), 'object-identity-mismatch'),
                (self.ref, [], 'wrong-map-bucket'),
            ]:
                with self.assertRaisesRegex(RecordError, code):
                    maps._node(ref, self.raw, prefix)

    def test_large_or_nonbytes_bypass_and_lru_eviction(self):
        large = maps.build_map([(str(i) + 'x' * 1000, self.value) for i in range(16)])
        ref, raw = dict(large.objects).popitem()
        self.assertGreater(len(raw), maps._NODE_CACHE_BYTES)
        with maps.command_map_reads(), patch.object(maps, '_parse_node', wraps=maps._parse_node) as parse:
            for value in (raw, bytearray(self.raw), memoryview(self.raw)):
                args = (ref, value, ()) if value is raw else (self.ref, value, ())
                for _ in range(2):
                    if type(value) is bytes:
                        self.assertEqual(len(maps._node(*args)[1]), 16)
                    else:
                        with self.assertRaises(RecordError) as refused:
                            maps._node(*args)
                        with self.assertRaises(RecordError) as direct:
                            maps._parse_node(*args)
                        self.assertEqual(refused.exception.code, direct.exception.code)
            self.assertEqual(parse.call_count, 10)
            entries = [maps.build_map([(str(i), self.value)]).objects[0] for i in range(65)]
            for entry in entries[:64]:
                maps._node(*entry, ())
            maps._node(*entries[0], ())
            maps._node(*entries[64], ())
            maps._node(*entries[0], ())
            maps._node(*entries[1], ())
            self.assertEqual(parse.call_count, 10 + 66)

    def test_cli_exit_exception_nested_commands_and_late_iterator(self):
        saved = []
        def fail_inside_command(**kwargs):
            saved.append(copy_context())
            for _ in range(2):
                maps._node(*self.args)
            raise RuntimeError('end command')
        with patch.object(maps, '_parse_node', wraps=maps._parse_node) as parse:
            with maps.command_map_reads():
                maps._node(*self.args)
                lazy = maps.scan_map(self.ref, lambda _: self.raw)
                with patch.object(cli, 'parser', side_effect=fail_inside_command):
                    for _ in range(2):
                        with self.assertRaisesRegex(RuntimeError, 'end command'):
                            cli.main([])
                maps._node(*self.args)
                self.assertEqual(parse.call_count, 3)
            for context in saved:
                for _ in range(2):
                    context.run(maps._node, *self.args)
            self.assertEqual(len(list(lazy)), 2)
            self.assertEqual(parse.call_count, 8)
