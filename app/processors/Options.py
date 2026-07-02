#!/usr/bin/env python3
"""
hedge_planner.py

Simple options payoff explorer for QQQ (or any underlying).

- Define multiple option legs (calls/puts, long/short, any strike/premium/contracts)
- Compute total P/L at different underlying prices
- See a payoff table
- Optional payoff plot if matplotlib is installed

Run:
    python hedge_planner.py

"""

from dataclasses import dataclass, field
from typing import List
import math

try:
    import matplotlib.pyplot as plt
    HAS_MPL = True
except ImportError:
    HAS_MPL = False


@dataclass
class OptionLeg:
    """
    Represents a single option leg.
    kind: 'call' or 'put'
    side: 'long' or 'short'
    strike: float
    premium: float  # price paid/received per contract (1 option) in dollars
    contracts: int = 1

    Payoff convention:
    - Long: P/L = intrinsic - premium
    - Short: P/L = premium - intrinsic
    All scaled by 100 * contracts.
    """
    kind: str          # 'call' or 'put'
    side: str          # 'long' or 'short'
    strike: float
    premium: float
    contracts: int = 1

    def payoff_at_price(self, underlying: float) -> float:
        # intrinsic value per option at this underlying price
        if self.kind.lower() == "call":
            intrinsic = max(underlying - self.strike, 0.0)
        elif self.kind.lower() == "put":
            intrinsic = max(self.strike - underlying, 0.0)
        else:
            raise ValueError(f"Unknown kind: {self.kind}")

        # P/L per option
        if self.side.lower() == "long":
            pl_per_option = intrinsic - self.premium
        elif self.side.lower() == "short":
            pl_per_option = self.premium - intrinsic
        else:
            raise ValueError(f"Unknown side: {self.side}")

        total_pl = pl_per_option * 100 * self.contracts
        return total_pl


@dataclass
class Strategy:
    """Collection of option legs."""
    legs: List[OptionLeg] = field(default_factory=list)
    name: str = "Custom Strategy"

    def total_cost(self) -> float:
        """
        Net amount paid (positive) or received (negative) to open all legs.
        Long legs are cash outflows, short legs are inflows.
        """
        total = 0.0
        for leg in self.legs:
            leg_cost = leg.premium * 100 * leg.contracts
            if leg.side.lower() == "short":
                leg_cost *= -1
            total += leg_cost
        return total

    def payoff_at_price(self, underlying: float) -> float:
        return sum(leg.payoff_at_price(underlying) for leg in self.legs)

    def describe(self) -> None:
        print(f"\n=== Strategy: {self.name} ===")
        for i, leg in enumerate(self.legs, start=1):
            print(
                f" Leg {i}: {leg.side.upper()} {leg.contracts} x "
                f"{leg.kind.upper()} @ {leg.strike}, premium={leg.premium}"
            )

    def payoff_table(
        self,
        start_price: float,
        end_price: float,
        step: float
    ) -> List[tuple]:
        """Return list of (price, total_pl)."""
        prices = []
        p = start_price
        # avoid floating drift
        while p <= end_price + 1e-9:
            prices.append(round(p, 2))
            p += step

        return [(price, self.payoff_at_price(price)) for price in prices]

    def print_payoff_table(
        self,
        start_price: float,
        end_price: float,
        step: float
    ) -> None:
        table = self.payoff_table(start_price, end_price, step)
        total_cost = self.total_cost()
        print("\nUnderlying\tTotal Cost Paid ($)\tP/L ($)")
        print("-" * 50)
        for price, pl in table:
            print(f"{price:10.2f}\t{total_cost:18,.2f}\t{pl:,.2f}")

    def plot_payoff(
        self,
        start_price: float,
        end_price: float,
        step: float
    ) -> None:
        if not HAS_MPL:
            print("matplotlib is not installed. Run `pip install matplotlib` to enable plotting.")
            return

        table = self.payoff_table(start_price, end_price, step)
        prices = [row[0] for row in table]
        pls = [row[1] for row in table]

        plt.figure()
        plt.axhline(0, linestyle="--")
        plt.plot(prices, pls)
        plt.xlabel("Underlying Price")
        plt.ylabel("Total P/L ($)")
        plt.title(self.name)
        plt.grid(True)
        plt.show()


def prompt_float(prompt: str) -> float:
    while True:
        try:
            return float(input(prompt + " ").strip())
        except ValueError:
            print("Please enter a valid number.")


def prompt_int(prompt: str) -> int:
    while True:
        try:
            return int(input(prompt + " ").strip())
        except ValueError:
            print("Please enter a valid integer.")


def build_strategy_interactively() -> Strategy:
    print("\n=== Build a Custom Options Strategy ===")
    name = input("Strategy name (e.g. 'QQQ Roth Crash Hedge'): ").strip()
    if not name:
        name = "Custom Strategy"

    legs: List[OptionLeg] = []

    while True:
        print("\nAdd an option leg:")
        kind = input("  Kind ('call' or 'put'): ").strip().lower()
        while kind not in ("call", "put"):
            kind = input("  Please enter 'call' or 'put': ").strip().lower()

        side = input("  Side ('long' or 'short'): ").strip().lower()
        while side not in ("long", "short"):
            side = input("  Please enter 'long' or 'short': ").strip().lower()

        strike = prompt_float("  Strike price:")
        premium = prompt_float("  Premium per option (dollars) [price you pay if long / receive if short]:")
        contracts = prompt_int("  Number of contracts:")

        leg = OptionLeg(kind=kind, side=side, strike=strike, premium=premium, contracts=contracts)
        legs.append(leg)

        more = input("Add another leg? (y/n): ").strip().lower()
        if more != "y":
            break

    return Strategy(legs=legs, name=name)


def main():
    print("============================================")
    print("   QQQ / Options Hedge Planner (Python)     ")
    print("============================================")

    print("\nYou can either:")
    print("  1) Build a strategy interactively")
    print("  2) Load a sample template for a crash hedge (you fill in premiums)")
    print("  3) Load a predefined crash hedge template (hardcoded premiums)")
    choice = input("Choose 1, 2, or 3: ").strip()

    if choice == "2":
        # Sample structure: defined-risk version is safer for Roth.
        # Here we illustrate:
        # - Short put spread (e.g., 580/560) to collect credit (30-day expiry prices)
        # - Long crash put spread (e.g., 510/460) as protection (60-day expiry prices)
        #
        # YOU MUST ENTER REAL PREMIUMS from your broker.
        print("\n=== Sample Crash Hedge Template (Defined-Risk) ===")
        print("We'll create a structure like:")
        print("  - SHORT 580/560 put spread (~30 days)")
        print("  - LONG 510/460 put spread (~60 days)")
        print("You'll enter the premiums from Fidelity for each leg.")

        contracts = prompt_int("Number of contracts (e.g., 1, 2, 3):")

        # Short 580 put
        prem_short_580 = prompt_float("Premium RECEIVED for SHORT 580 put (30d):")
        # Long 560 put
        prem_long_560 = prompt_float("Premium PAID for LONG 560 put (30d):")

        # Long 510 put (60d)
        prem_long_510 = prompt_float("Premium PAID for LONG 510 put (60d):")
        # Short 460 put (60d)
        prem_short_460 = prompt_float("Premium RECEIVED for SHORT 460 put (60d):")

        legs = [
            OptionLeg(kind="put", side="short", strike=580, premium=prem_short_580, contracts=contracts),
            OptionLeg(kind="put", side="long", strike=560, premium=prem_long_560, contracts=contracts),
            OptionLeg(kind="put", side="long", strike=510, premium=prem_long_510, contracts=contracts),
            OptionLeg(kind="put", side="short", strike=460, premium=prem_short_460, contracts=contracts),
        ]
        strategy = Strategy(legs=legs, name="QQQ Defined-Risk Crash Hedge (Template)")
    elif choice == "3":
        legs = [
            OptionLeg(kind="put", side="short", strike=580, premium=11.46, contracts=1),
            OptionLeg(kind="put", side="long", strike=560, premium=7.21, contracts=1),
            OptionLeg(kind="put", side="long", strike=510, premium=4.4, contracts=1),
            OptionLeg(kind="put", side="short", strike=460, premium=2.02, contracts=1),
        ]
        strategy = Strategy(legs=legs, name="QQQ Defined-Risk Crash Hedge (Template - Preloaded Premiums)")
    else:
        strategy = build_strategy_interactively()

    strategy.describe()

    print("\n=== Payoff Range Settings ===")
    start_price = prompt_float("Start underlying price (e.g. 400):")
    end_price = prompt_float("End underlying price (e.g. 700):")
    step = prompt_float("Step (e.g. 10):")

    strategy.print_payoff_table(start_price, end_price, step)

    plot_choice = input("\nPlot payoff chart? (y/n): ").strip().lower()
    if plot_choice == "y":
        strategy.plot_payoff(start_price, end_price, step)

    print("\nDone. You can re-run this script to explore different structures and premiums.")


if __name__ == "__main__":
    main()
