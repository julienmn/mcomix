"""Manager code for spawned processes in multiprocessing implementation
of PDF extractor."""

import sys
import threading
import multiprocessing as mp
from multiprocessing.managers import BaseManager, BaseProxy

from collections.abc import Iterable, Iterator
from multiprocessing.context import BaseContext
from typing import TYPE_CHECKING, cast


def worker_context() -> BaseContext:
    """How the worker process is started: never by forking MComix.

    A forked worker starts with everything MComix has loaded, GTK
    included, and PyMuPDF up to 1.24.5 crashes when its extension is
    loaded after GTK 4.  Forkserver starts workers from a clean process
    of its own, and is Python 3.14's default on Linux; Windows has only
    spawn.
    """
    return mp.get_context('spawn' if sys.platform == 'win32' else 'forkserver')


class GeneratorProxy(BaseProxy):
    """Proxy type for generator objects.

    A manager hands back a proxy rather than a value, and the default
    proxy has no way to step a generator: what crosses the process
    boundary here is a __next__ call at a time, so a listing arrives
    page by page rather than all at once at the end.
    """

    _exposed_ = ['__next__']

    def __iter__(self) -> 'GeneratorProxy':
        return self

    def __next__(self) -> str:
        # typeshed declares _callmethod as returning None; it actually hands
        # back whatever the proxied call returned, here a page filename.
        return cast(str, self._callmethod('__next__'))


class WorkerProxy(BaseProxy):
    """Proxy type for FitzWorker methods.

    This code will run in the child processes, when triggered by
    the registered methods of the Manager.
    """

    filename: str | None = None

    @classmethod
    def _open(cls, filename: str) -> str | None:
        """Remember which document the calls below are about, and load
        PyMuPDF: why it cannot be loaded, or None.

        The worker process holds this for as long as it lives, so the
        document is named once rather than with every call.  A PyMuPDF
        that is installed can still fail to load, such as one built
        against a library a system update replaced.
        """
        cls.filename = filename
        try:
            from .child import FitzWorker  # noqa: F401
        except ImportError as ex:
            return str(ex)
        return None

    @classmethod
    def _count_pages(cls) -> int:
        """How many pages the document has."""
        # Imported here, in the worker: the module imports PyMuPDF, which
        # the process drawing the window is to be kept free of.
        from .child import FitzWorker
        w = FitzWorker(cls.filename)
        return w.page_count()

    @classmethod
    def _table_of_contents(cls) -> list[tuple[int, str]]:
        """The (page, title) entries of the document's outline."""
        from .child import FitzWorker
        w = FitzWorker(cls.filename)
        return w.table_of_contents()

    @classmethod
    def _list_pages(cls) -> Iterator[str]:
        """A name for every page, as a generator the parent steps."""
        from .child import FitzWorker
        w = FitzWorker(cls.filename)
        return w.iter_contents()

    @classmethod
    def _extract_pages(cls, entries: Iterable[str], save_path: str) -> Iterator[str]:
        """Write each of <entries> into <save_path>, naming it as it lands."""
        from .child import FitzWorker
        w = FitzWorker(cls.filename)
        for e in entries:
            w.extract_file(e, save_path)
            yield e


class FitzManager(BaseManager):
    """Multiprocessing manager to hold proxied worker callables.

    The register() calls below install each of these as a method of the
    class, so they exist only at run time; they are declared here for
    what they take and give back.
    """

    if TYPE_CHECKING:
        def open(self, filename: str) -> BaseProxy: ...
        def page_count(self) -> BaseProxy: ...
        def table_of_contents(self) -> BaseProxy: ...
        def iter_contents(self) -> Iterator[str]: ...
        def extract_pages(self, entries: Iterable[str],
                          save_path: str) -> Iterator[str]: ...


FitzManager.register('open', WorkerProxy._open)
FitzManager.register('page_count', WorkerProxy._count_pages)
FitzManager.register('table_of_contents', WorkerProxy._table_of_contents)
FitzManager.register('iter_contents', WorkerProxy._list_pages, proxytype=GeneratorProxy)
FitzManager.register('extract_pages', WorkerProxy._extract_pages, proxytype=GeneratorProxy)


class FitzProcessWrangler(threading.local):
    """Thread-local state object holding a FitzManager instance.

    This is necessary so that each Mcomix extractor thread has its own
    FitzManager instance (and, therefore, its own worker process).
    """

    def __init__(self, filename: str, log_level: int | None) -> None:
        self.mgr = FitzManager(ctx=worker_context())
        self.mgr.start()
        #: Why the worker cannot load PyMuPDF, or None.
        self.cannot_load = cast(str | None,
                                self.mgr.open(filename)._getvalue())
        self.log = mp.get_logger()
        if log_level is not None:
            self.log.setLevel(log_level)

    def page_count(self) -> int:
        """Get the number of pages in the PDF.

        A registered call answers with a proxy for its result rather than
        the result, which is fetched from it here: FitzArchive logged the
        proxy with %d, which raised once debug logging was on.
        """
        return cast(int, self.mgr.page_count()._getvalue())

    def table_of_contents(self) -> list[tuple[int, str]]:
        """The (page, title) entries of the document's outline, pages
        counted from zero."""
        return cast(list[tuple[int, str]],
                    self.mgr.table_of_contents()._getvalue())

    def iter_contents(self) -> Iterator[str]:
        """Return an iterator over all the page filenames in the PDF."""
        return self.mgr.iter_contents()

    def extract_pages(self, page_list: Iterable[str],
                      destination_dir: str) -> Iterator[str]:
        """Extract the listed pages to the given directory."""
        return self.mgr.extract_pages(page_list, destination_dir)


# Test code, this module can be called directly with one argument (a PDF
# filename), and will print a list of all pages in the PDF (produced by
# a spawned FitzWorker process)
if __name__ == "__main__":
    mp.freeze_support()
    mp.set_start_method('spawn')
    infile = sys.argv[1]
    import logging
    wrangler = FitzProcessWrangler(infile, log_level=logging.DEBUG)

    print(f"All pages in PDF {infile}:")
    for file in wrangler.iter_contents():
        print(f"  {file}")
