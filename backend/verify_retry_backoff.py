"""Standalone entry point for the provider reliability regression checks."""
import unittest

from tests.test_agent_reliability import ReliabilityTests


if __name__ == "__main__":
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(ReliabilityTests)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    raise SystemExit(not result.wasSuccessful())
