"""The proposal workflow: write content, let a person decide, then update the store."""

from __future__ import annotations

import logging

from llm_core import LLMClient, LLMError
from shop_core import Product, ShopClient, ShopError

from .generate import GenerationError, generate
from .notify import ConsoleNotifier, Notifier
from .publish import changed_fields
from .store import Proposal, ProposalStore

logger = logging.getLogger(__name__)


class ProposalNotFoundError(Exception):
    """No proposal has this id."""


class ProposalConflictError(Exception):
    """The proposal cannot be decided this way in its current state."""


class ProposalService:
    def __init__(
        self,
        shop: ShopClient,
        llm: LLMClient,
        store: ProposalStore,
        notifier: Notifier | None = None,
    ) -> None:
        self.shop = shop
        self.llm = llm
        self.store = store
        self.notifier = ConsoleNotifier() if notifier is None else notifier

    def propose(self, handle: str) -> Proposal:
        """Write content for a product and save it as a proposal. Live content is not touched."""
        return self._propose(self.shop.get_product_by_handle(handle))

    def get(self, proposal_id: int) -> Proposal:
        proposal = self.store.get(proposal_id)
        if proposal is None:
            raise ProposalNotFoundError(f"no proposal {proposal_id}")
        return proposal

    def approve(self, proposal_id: int, *, accept_issues: bool = False) -> Proposal:
        """Write the proposal to the store, unless the product changed in the meantime."""
        proposal = self.get(proposal_id)
        if proposal.state != "pending" or proposal.update is None:
            raise ProposalConflictError(f"proposal {proposal_id} is {proposal.state}")
        if proposal.result.issues and not accept_issues:
            raise ProposalConflictError(
                "the automatic checks found problems; read `issues`, then send "
                "accept_issues=true to approve anyway"
            )
        # Taking the proposal first means that two clicks cannot both write to the store.
        if not self.store.move(proposal_id, from_states=("pending",), to="applying"):
            raise ProposalConflictError(f"proposal {proposal_id} was just decided")
        try:
            product = proposal.product
            now = self.shop.get_product(product.id)
            if changed := changed_fields(product, now, proposal.update):
                raise ProposalConflictError(
                    f"the product changed since this was written ({', '.join(changed)}); "
                    "create a new proposal"
                )
            self.shop.update_product(product.id, proposal.update)
        except Exception:
            self.store.move(proposal_id, from_states=("applying",), to="pending")
            raise
        self.store.move(proposal_id, from_states=("applying",), to="approved")
        return self._mirrored(proposal_id)

    def reject(self, proposal_id: int, reason: str | None = None) -> Proposal:
        self.get(proposal_id)
        open_states = ("pending", "needs_input")
        if not self.store.move(proposal_id, from_states=open_states, to="rejected", reason=reason):
            raise ProposalConflictError(f"proposal {proposal_id} is {self.get(proposal_id).state}")
        return self._mirrored(proposal_id)

    def handle_delivery(self, webhook_id: str, product_id: str) -> None:
        """Do the work of an accepted webhook. Failures are recorded and reported."""
        try:
            proposal = self._propose(self.shop.get_product(product_id))
        except (ShopError, LLMError, GenerationError) as exc:
            logger.error("webhook=%s product=%s failed: %s", webhook_id, product_id, exc)
            self.store.finish_delivery(webhook_id, error=str(exc))
            self.notifier.notify(f"No content proposal for new product {product_id}: {exc}")
            return
        except Exception as exc:
            self.store.finish_delivery(webhook_id, error=repr(exc))
            raise
        self.store.finish_delivery(webhook_id)
        self.notifier.notify(format_notice(proposal))

    def resume(self, deliveries: list[tuple[str, str]]) -> None:
        for webhook_id, product_id in deliveries:
            self.handle_delivery(webhook_id, product_id)

    def _propose(self, product: Product) -> Proposal:
        result = generate(product, self.llm)
        return self._mirrored(self.store.add(product, result).id)

    def _mirrored(self, proposal_id: int) -> Proposal:
        """Copy the proposal into the product's metafield. SQLite stays the record."""
        proposal = self.get(proposal_id)
        data = proposal.model_dump(mode="json", exclude={"product"})
        try:
            self.shop.save_proposal(proposal.product.id, data)
        except ShopError as exc:
            logger.warning("proposal=%d metafield not updated: %s", proposal_id, exc)
        return proposal


def format_notice(proposal: Proposal) -> str:
    result = proposal.result
    lines = [f"New product: {proposal.product.title}"]
    if result.missing:
        lines.append(f"Cannot write content yet. Missing: {', '.join(result.missing)}")
    else:
        lines.append(f"Proposal {proposal.id} is waiting for review.")
    if result.issues:
        lines.append(f"Problems found by the checks: {len(result.issues)}")
    if result.content and result.content.questions:
        lines += ["Questions:", *(f"- {question}" for question in result.content.questions)]
    return "\n".join(lines)
