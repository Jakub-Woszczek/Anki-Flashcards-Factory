"""Compatibility import for saved benchmark commands; runtime shares the same quota guard."""

from external_apis.image_quota import QuotaStop, RequestBudget

__all__ = ["QuotaStop", "RequestBudget"]
