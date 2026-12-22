import pytest

from llm_core import LLMError
from product_content.dry_run import template_llm
from product_content.publish import build_update
from product_content.schemas import Issue
from product_content.service import ProposalConflictError, ProposalService
from product_content.store import ProposalStore
from shop_core import FakeShop, ProductUpdate, Seo, ShopError

HANDLE = "harbor-dining-table"  # two images, tags "table" and "dining"
THIN = "cove-side-table"


class Notices(list):
    notify = list.append


@pytest.fixture
def service(tmp_path):
    return ProposalService(
        FakeShop(), template_llm(), ProposalStore(tmp_path / "proposals.db"), Notices()
    )


def product(service, handle=HANDLE):
    return service.shop.get_product_by_handle(handle)


def test_a_proposal_leaves_the_live_content_alone(service):
    before = product(service)
    proposal = service.propose(HANDLE)
    assert proposal.state == "pending"
    assert product(service) == before
    assert service.shop.proposals[before.id]["state"] == "pending"


def test_approval_writes_exactly_the_shown_update(service):
    before = product(service)
    proposal = service.approve(service.propose(HANDLE).id)
    after = product(service)
    content = proposal.result.content
    assert proposal.state == "approved"
    assert proposal.decided_at
    assert after.description_html == content.description_html
    assert after.seo == Seo(title=content.seo_title, description=content.meta_description)
    assert [image.alt for image in after.images] == content.image_alts
    assert (after.title, after.variants, after.attributes) == (
        before.title,
        before.variants,
        before.attributes,
    )
    assert service.shop.updates == [(before.id, proposal.update)]
    assert service.shop.proposals[before.id]["state"] == "approved"


def test_tags_are_added_and_never_removed(service):
    content = service.propose(HANDLE).result.content
    content.tags = ["Dining", "oak"]
    assert build_update(product(service), content).tags == ["table", "dining", "oak"]


def test_a_decided_proposal_cannot_be_decided_again(service):
    first = service.approve(service.propose(HANDLE).id)
    second = service.reject(service.propose(HANDLE).id, "too dry")
    assert (second.state, second.reason) == ("rejected", "too dry")
    for proposal in (first, second):
        with pytest.raises(ProposalConflictError):
            service.approve(proposal.id)
        with pytest.raises(ProposalConflictError):
            service.reject(proposal.id)
    assert len(service.shop.updates) == 1


def test_a_new_proposal_replaces_the_undecided_one(service):
    old, new = service.propose(HANDLE), service.propose(HANDLE)
    assert service.get(old.id).state == "superseded"
    assert [p.id for p in service.store.proposals("pending")] == [new.id]


def test_thin_product_has_nothing_to_approve(service):
    proposal = service.propose(THIN)
    assert proposal.state == "needs_input"
    assert proposal.update is None
    with pytest.raises(ProposalConflictError, match="needs_input"):
        service.approve(proposal.id)


def test_open_issues_must_be_accepted(service):
    result = service.propose(HANDLE).result
    result.issues = [Issue(field="tags", message="unsupported")]
    proposal = service.store.add(product(service), result)
    with pytest.raises(ProposalConflictError, match="accept_issues"):
        service.approve(proposal.id)
    assert service.approve(proposal.id, accept_issues=True).state == "approved"


@pytest.mark.parametrize(
    ("edit", "named"),
    [
        (ProductUpdate(description_html="<p>Edited by hand</p>"), "description"),
        (ProductUpdate(seo=Seo(title="Mine")), "SEO text"),
        (ProductUpdate(tags=["sale"]), "tags"),
        (ProductUpdate(title="Renamed"), "product data"),
    ],
)
def test_approval_never_overwrites_a_newer_edit(service, edit, named):
    proposal = service.propose(HANDLE)
    edited = service.shop.update_product(proposal.product.id, edit)
    with pytest.raises(ProposalConflictError, match=named):
        service.approve(proposal.id)
    assert product(service) == edited
    assert service.get(proposal.id).state == "pending"


def test_an_approval_that_failed_halfway_can_be_repeated(service, monkeypatch):
    proposal = service.propose(HANDLE)
    write = service.shop.update_product

    def only_alt_text(product_id, update):
        write(product_id, ProductUpdate(image_alts=update.image_alts))
        raise ShopError("down")

    monkeypatch.setattr(service.shop, "update_product", only_alt_text)
    with pytest.raises(ShopError):
        service.approve(proposal.id)
    assert service.get(proposal.id).state == "pending"

    monkeypatch.setattr(service.shop, "update_product", write)
    assert service.approve(proposal.id).state == "approved"


def test_a_metafield_error_does_not_lose_the_proposal(service, monkeypatch, caplog):
    def fail(*args):
        raise ShopError("down")

    monkeypatch.setattr(service.shop, "save_proposal", fail)
    assert service.approve(service.propose(HANDLE).id).state == "approved"
    assert "metafield not updated" in caplog.text


def test_failed_delivery_is_recorded_and_reported(service, monkeypatch):
    def fail(**kwargs):
        raise LLMError("overloaded")

    monkeypatch.setattr(service.llm, "_call", fail)
    service.store.add_delivery("w1", product(service).id)
    service.handle_delivery("w1", product(service).id)
    assert service.store.pending_deliveries() == []
    assert "overloaded" in service.notifier[0]


def test_proposals_survive_a_restart(service, tmp_path):
    proposal = service.propose(HANDLE)
    service.store.move(proposal.id, from_states=("pending",), to="applying")
    service.store.close()
    reopened = ProposalStore(tmp_path / "proposals.db")
    reopened.release_interrupted()
    assert reopened.get(proposal.id) == proposal
