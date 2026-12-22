"""Command line: `uv run python -m shop_agent {orders,policies}`."""

from __future__ import annotations

import argparse
import sys

from shop_core import SAMPLE_NOW, Order, load_orders

from .policies import load_policies, policy_prompt


def cmd_orders(args: argparse.Namespace) -> int:
    """List the sample orders, or print one in full."""
    orders = load_orders()
    if args.number:
        number = f"#{args.number.lstrip('#')}"
        match = next((order for order in orders if order.number == number), None)
        if match is None:
            print(f"FAILED: no sample order {number}", file=sys.stderr)
            return 1
        print(match.model_dump_json(indent=2))
        return 0
    print(f"{'order':<7}{'placed':<12}{'payment':<20}{'delivery':<38}{'total USD':>10}")
    for order in orders:
        print(
            f"{order.number:<7}{order.created_at:%Y-%m-%d}  {order.financial_status:<20}"
            f"{_delivery(order):<38}{order.total_usd:>10}"
        )
    print(f"\n{len(orders)} sample orders, as of {SAMPLE_NOW:%Y-%m-%d}")
    return 0


def cmd_policies(args: argparse.Namespace) -> int:
    """List the store policies, or print one in full."""
    policies = load_policies()
    if args.id:
        if args.id not in policies:
            print(f"FAILED: no policy {args.id}; try {', '.join(policies)}", file=sys.stderr)
            return 1
        print(f"{policies[args.id].title}\n\n{policies[args.id].body}")
        return 0
    for policy in policies.values():
        print(f"{policy.id:<20}{policy.title}")
    print(f"\n{len(policies)} policies, {len(policy_prompt()):,} characters in the prompt")
    return 0


def _delivery(order: Order) -> str:
    if order.cancelled_at:
        return "cancelled"
    parcels = ", ".join(shipment.status for shipment in order.shipments)
    if order.fulfillment_status == "partially_fulfilled":
        return f"{parcels}, rest not shipped"
    return parcels or "not shipped"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="shop_agent")
    sub = parser.add_subparsers(dest="command", required=True)
    orders = sub.add_parser("orders", help="Show the sample orders the assistant answers about.")
    orders.add_argument("number", nargs="?", help="Print this order in full, for example 3028.")
    orders.set_defaults(run=cmd_orders)
    policies = sub.add_parser("policies", help="Show the store policies the assistant cites.")
    policies.add_argument("id", nargs="?", help="Print this policy in full, for example returns.")
    policies.set_defaults(run=cmd_policies)
    args = parser.parse_args(argv)
    return args.run(args)


if __name__ == "__main__":
    raise SystemExit(main())
