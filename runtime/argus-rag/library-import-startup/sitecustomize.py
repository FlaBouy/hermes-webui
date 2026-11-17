"""Library-only exact-module source loading; no remote directory cache fills.

Activated only by this LaunchAgent's private PYTHONPATH. Normal OS file access
still applies. No source health, indexing success or permission is inferred.
"""
import sys as _sys
import posix as _os
import _io
import _frozen_importlib_external as _external

_REMOTE = '/Users/rick/Mounts/Z/DATA/n8n_share/Staging/RAG-build'
_MODULES = {'jarvis_rag_poc': 'jarvis_rag_poc.py', 'rag_config': 'rag_config.py'}


class _ExactSourceLoader:
    def __init__(self, name, path):
        self.name, self.path = name, path

    def create_module(self, spec):
        return None

    def exec_module(self, module):
        # No listing, stat, realpath, bytecode-cache read/write or replacement
        # source. The same existing .py file is opened under normal OS checks.
        fd = _os.open(self.path, _os.O_RDONLY | _os.O_NOFOLLOW)
        with _io.FileIO(fd, 'r', closefd=True) as stream:
            source = stream.read(2_000_001)
        if len(source) > 2_000_000:
            raise ImportError('RAG module source exceeds qualified size bound')
        module.__file__ = self.path
        exec(compile(source, self.path, 'exec', dont_inherit=True), module.__dict__)

    def is_package(self, fullname):
        return False


class _ExactRagFinder:
    def find_spec(self, fullname, target=None):
        filename = _MODULES.get(fullname)
        if filename is None:
            return None
        path = _REMOTE + '/' + filename
        return _external.spec_from_file_location(fullname, path,
                    loader=_ExactSourceLoader(fullname, path))

    def invalidate_caches(self):
        pass  # no directory/bytecode cache; normal sys.modules semantics retained


# The Library watcher and its POC children insert this exact source directory.
# Suppress only that directory's FileFinder cache fill, never other search roots.
_sys.path_importer_cache[_REMOTE] = _ExactRagFinder()
