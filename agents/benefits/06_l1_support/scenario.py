"""Adapter for the native Foundry L1 support prompt agent."""

from agents.benefits.common import SUPPORT, build_handle as build_prompt_handle


def build_handle():
    return build_prompt_handle(SUPPORT)
