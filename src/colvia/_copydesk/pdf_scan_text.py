"""Keep a searchable scan's invisible text layer out of the copy."""
from functools import cached_property
from unicodedata import category

from pdfminer.layout import LTChar
from pdfminer.pdfinterp import PDFPageInterpreter
from pdfplumber.page import Page, PDFPageAggregatorWithMarkedContent


class _RenderModeAggregator(PDFPageAggregatorWithMarkedContent):
    def render_string(self, textstate, seq, ncs, graphicstate):
        # The interpreter supplies a graphics-state copy for each text run.
        # Keep normal glyph advances, including for a visible run that follows.
        graphicstate.copydesk_invisible_text = textstate.render == 3
        return super().render_string(textstate, seq, ncs, graphicstate)


class _RenderModePage(Page):
    def __init__(self, source, *, legacy):
        super().__init__(source.pdf, source.page_obj, source.page_number, source.initial_doctop)
        self.legacy = legacy

    @cached_property
    def layout(self):
        device = _RenderModeAggregator(self.pdf.rsrcmgr, pageno=self.page_number,
                                       laparams=self.pdf.laparams)
        PDFPageInterpreter(self.pdf.rsrcmgr, device).process_page(self.page_obj)
        return device.get_result()

    def process_object(self, obj):
        result = super().process_object(obj)
        if isinstance(obj, LTChar):
            if getattr(obj.graphicstate, 'copydesk_invisible_text', False):
                result['search_only'] = True
            if not self.legacy:
                result['text'] = ''.join(
                    ' ' if char not in '\r\n' and category(char) in {'Cc', 'Cf', 'Cs'} else char
                    for char in result['text'].replace('\u00ad', '-'))
        return result


def extraction_page(source, *, legacy=False):
    page = _RenderModePage(source, legacy=legacy)
    if page.images:
        return page.filter(lambda obj: not obj.get('search_only', False))
    return page
