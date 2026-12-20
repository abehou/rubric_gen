"""Keep the normal GLM judge bounds for standard inputs and admit large papers intact."""
import importlib.util
import sys

LARGE_BYTES = 2_000_000

def install():
    from rubric_gen.submission_revision.judging import full_rubric_protocol as regular, executor, preflight
    if getattr(regular, '_paperbench_large', False):
        return
    # The second instance computes, records and validates its own larger byte allowance.
    # Existing evaluations continue to use the original protocol and its exact limits.
    name = regular.__name__ + '_large'
    loader = importlib.util.spec_from_file_location(name, regular.__file__)
    large = importlib.util.module_from_spec(loader)
    sys.modules[name] = large
    loader.loader.exec_module(large)
    assert regular.FULL_RUBRIC_MAX_REQUEST_CONTENT_BYTES_PER_CALL == 1_000_000
    large.FULL_RUBRIC_MAX_REQUEST_CONTENT_BYTES_PER_CALL = LARGE_BYTES
    large.FullRubricJudgeError = regular.FullRubricJudgeError

    def bounded(standard, expanded):
        def dispatch(*args, **kw):
            try:
                return standard(*args, **kw)
            except regular.FullRubricJudgeError as exc:
                if not str(exc).startswith('FullRubric request content is '):
                    raise
            return expanded(*args, **kw)
        return dispatch

    regular.build_full_rubric_run_spec = executor.build_full_rubric_run_spec = bounded(
        regular.build_full_rubric_run_spec, large.build_full_rubric_run_spec)
    regular.preflight_full_rubric_generation = bounded(
        regular.preflight_full_rubric_generation, large.preflight_full_rubric_generation)
    preflight.full_rubric_cost_shape = bounded(
        regular.full_rubric_cost_shape, large.full_rubric_cost_shape)
    read = regular.FullRubricRunSpec.from_json

    @classmethod
    def from_json(cls, obj):
        n = obj.get('request_content_bytes_per_call') if type(obj) is dict else None
        if type(n) is int and n > regular.FULL_RUBRIC_MAX_REQUEST_CONTENT_BYTES_PER_CALL:
            return large.FullRubricRunSpec.from_json(obj)
        return read(obj)

    regular.FullRubricRunSpec.from_json = from_json
    regular._paperbench_large = True
