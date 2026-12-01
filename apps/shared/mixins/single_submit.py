"""
One save per rendered admin form.

Django's admin has nothing to say about the same form being sent twice. A
double-clicked save button, a reloaded result page and the back button each
reach the view as an ordinary, complete, valid submission, so a view that
books a record and moves a balance does both of those again.

These two mixins close that off. The admin hands every rendered form a token,
the template sends it back with the submission, and the form spends it on the
first save: a replay arrives carrying a token that is already spent and is
turned away before it reaches the database. Two deliberate identical records
are still allowed, because they are typed into two separately loaded forms and
so carry two different tokens.
"""

import logging
import re
import uuid

from django.core.cache import cache

logger = logging.getLogger(__name__)

TOKEN_FIELD = "submit_token"
TOKEN_CONTEXT_KEY = "single_submit_token"

# A spent token only has to outlive the resubmits that follow one page load:
# the double-click, the reload, the back button. Half an hour covers those by a
# wide margin while still letting the keys expire on their own.
TOKEN_TTL_SECONDS = 60 * 30

# The token comes back from the browser and ends up in a cache key, so only the
# shape this module mints is honoured.
TOKEN_PATTERN = re.compile(r"[0-9a-f]{32}")

DUPLICATE_SUBMIT_ERROR = (
    "تم حفظ هذه العملية بالفعل، وهذه نسخة مكررة من نفس الحفظ. "
    "أعد تحميل الصفحة إذا كنت تريد إضافة عملية جديدة."
)


def new_submit_token():
    return uuid.uuid4().hex


def submitted_token(request):
    """The token this request carries, or an empty string if it carries none."""
    token = (request.POST.get(TOKEN_FIELD) or "").strip()
    return token if TOKEN_PATTERN.fullmatch(token) else ""


class SingleSubmitAdminMixin:
    """
    Hands every rendered change form a token for the matching template to post
    back. Mix in before ``admin.ModelAdmin``.
    """

    def render_change_form(self, request, context, *args, **kwargs):
        # A re-render after a failed save gets the token it was sent, not a
        # fresh one: minting a new token here would let the operator through on
        # the next click with the very save this guard just turned away.
        context[TOKEN_CONTEXT_KEY] = submitted_token(request) or new_submit_token()
        return super().render_change_form(request, context, *args, **kwargs)


class SingleSubmitFormMixin:
    """
    Turns away a second save of one rendered form. Mix in before
    ``forms.ModelForm``.

    Only additions are guarded. Editing is not what duplicates a record, and a
    form reopened to make a second edit has to stay usable.
    """

    def _post_clean(self):
        super()._post_clean()
        if self.instance.pk or self._errors:
            # An edit, or a submission the operator still has to correct and
            # send again: either way there is nothing to spend yet.
            return
        self._spend_submit_token()

    def _spend_submit_token(self):
        token = (self.data.get(TOKEN_FIELD) or "").strip()
        if not TOKEN_PATTERN.fullmatch(token):
            # No usable token: a page cached from before this guard existed, or
            # a client that drops hidden fields. There is nothing to compare
            # this submission against, so it goes through.
            return

        key = f"single-submit:{self._meta.model._meta.label_lower}:{token}"
        try:
            is_first_save = cache.add(key, True, TOKEN_TTL_SECONDS)
        except Exception:
            # The cache holds the only record of which tokens are spent, but
            # losing it must not stop money being recorded: a duplicate
            # transaction can be reversed, a finance desk that cannot save
            # anything at all cannot.
            logger.exception(
                "Could not check submit token %s; letting the save through", key
            )
            return

        if not is_first_save:
            self.add_error(None, DUPLICATE_SUBMIT_ERROR)
