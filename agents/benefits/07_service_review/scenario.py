"""Adapter for the native Foundry monthly service-review prompt agent."""

from agents.benefits.common import REVIEW, build_handle as build_prompt_handle


def build_handle():
    return build_prompt_handle(REVIEW)
