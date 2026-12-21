"""Stage shim for the offline FlashProve numeric error report (``sxc.py error-report``)."""

from . import flashprove


def prepare_run(args, out):
    flashprove.prepare_error_report(args, out)


def run(cfg, args, out):
    return flashprove.run_error_report(cfg, args, out)
