"""Windows owner review for the shared protected PPTX provider."""

from contextlib import contextmanager

from .pptx_pseudonym_driver import PagedReview, PptxDriver


@contextmanager
def open_pptx_provider(source, mapping, checkpoint, *, source_type='.pptx',csv_headings=False):
    from .windows_pseudonym_owner_review import OwnerReview

    review = PagedReview(OwnerReview)
    try:
        yield PptxDriver(source,mapping,checkpoint,review,source_type=source_type,csv_headings=csv_headings)
    finally:
        review.close()
