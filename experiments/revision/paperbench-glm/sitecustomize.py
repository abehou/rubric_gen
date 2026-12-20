"""Apply the same per-request bounds in this run's native judge subprocess."""
import os
import sys

if (os.environ.get('PAPERBENCH_GLM_LARGE_JUDGE') == '1'
        and os.path.basename(sys.argv[0]) == 'full_rubric_judge.py'):
    from large_requests import install
    install()
