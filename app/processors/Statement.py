import logging
from typing import Any, Callable, Dict, Tuple

from app.processors.StatementFactory import StatementFactory

StatementHandler = Callable[[str, str, str], Any]


class Statement:
    """
    Central dispatcher that maps detected PDF signatures to statement processors.

    Adding support for a new bank becomes a matter of:
        1. Updating StatementFactory with the bank's signature.
        2. Registering a handler via Statement.register(signature, handler).
    """

    _REGISTRY: Dict[str, StatementHandler] = {}

    def __init__(self, file_path: str, user_id: str):
        self.file_path = file_path
        self.user_id = user_id

    @classmethod
    def register(cls, signature: str, handler: StatementHandler):
        cls._REGISTRY[signature] = handler

    @classmethod
    def supported_signatures(cls) -> Tuple[str, ...]:
        return tuple(cls._REGISTRY.keys())

    def process(self) -> Any:
        signature = StatementFactory.detect(self.file_path)
        if not signature:
            raise ValueError(f"Unable to determine statement type for: {self.file_path}")

        handler = self._REGISTRY.get(signature)
        if not handler:
            raise ValueError(f"No processor registered for signature '{signature}'")

        logging.info("Routing %s (signature=%s)", self.file_path, signature)
        return handler(self.file_path, self.user_id, signature)


def _handle_fidelity_brokerage(file_path: str, user_id: str, signature: str) -> Any:
    from app.processors.Fidelity import Fidelity

    return Fidelity(file_path, user_id)


def _handle_fidelity_visa(file_path: str, user_id: str, signature: str) -> Any:
    from app.processors.FidelityVisa import FidelityVisa

    processor = FidelityVisa(file_path, user_id)
    processor.get_new_data()
    return processor


def _handle_chase_amazon_visa(file_path: str, user_id: str, signature: str) -> Any:
    from app.processors.ChaseVisa import ChaseVisa

    processor = ChaseVisa()
    processor.get_new_data()
    return processor


def _handle_td_waterhouse(file_path: str, user_id: str, signature: str) -> Any:
    from app.processors.TDWaterhouse import TDWaterhouse

    return TDWaterhouse(file_path, user_id)


# Built-in registrations
Statement.register("fidelity_brokerage", _handle_fidelity_brokerage)
Statement.register("fidelity_visa", _handle_fidelity_visa)
Statement.register("chase_amazon_visa", _handle_chase_amazon_visa)

for td_signature in ("td_waterhouse_roth", "td_waterhouse_traditional", "td_waterhouse_brokerage"):
    Statement.register(td_signature, _handle_td_waterhouse)
