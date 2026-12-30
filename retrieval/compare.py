"""Check a tiny posting list against hand-calculated BM25 contributions."""
import argparse
import ctypes as c
import math
from pathlib import Path

# Two query terms. The first occurs in documents 0 and 2, the second in 1 and 2.
# Each row has the document index and the frequencies in the body and title.
ROWS = [0, 2, 0, 2, 1, 1, 1, 1, 0, 2, 2, 0]
RANGES = [0, 2, 2, 4]
IDF = [2., 1.]
NORM = [1.2, 1.2, 1.2]


def reference(field):
    totals, counts = [0.] * len(NORM), [0] * len(NORM)
    for i, weight in enumerate(IDF):
        start, stop = RANGES[2*i:2*i+2]
        for j in range(start, stop):
            doc, frequency = ROWS[3*j], ROWS[3*j+field]
            if frequency:
                totals[doc] += weight * 2.2 * frequency / (frequency + NORM[doc])
                counts[doc] += 1
    return totals, counts


def native(path, field, ranges=RANGES):
    score = c.CDLL(str(path.resolve())).rag_bm25
    score.restype = c.c_uint64
    types = [c.c_uint32, c.c_uint64, c.c_double, c.c_double, c.c_double, c.c_uint32]
    inputs = [ROWS, ranges, IDF, NORM, [0.]*len(NORM), [0]*len(NORM)]
    arrays = [(t * len(xs))(*xs) for t, xs in zip(types, inputs)]
    score.argtypes = [v for t in types for v in (c.POINTER(t), c.c_size_t)] + [c.c_uint64]
    args = [v for array in arrays for v in (array, len(array))]
    if score(*args, field) != 1:
        raise ValueError('Invalid postings or field. Discard partial output.')
    return list(arrays[-2]), list(arrays[-1])


def check(result, expected):
    scores, counts = result
    if counts != expected[1] or len(scores) != len(expected[0]) or any(
        not math.isclose(x, y, rel_tol=1e-12, abs_tol=1e-12)
        for x, y in zip(scores, expected[0])
    ):
        raise AssertionError(result)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--library', type=Path, help='Trusted, locally built Blood library')
    lib = parser.parse_args().library
    for field, expected in [(1, ([2.75, 1., 3.375], [1, 1, 2])), (2, ([0., 0., 2.], [0, 0, 1]))]:
        check(reference(field), expected)
        if lib:
            check(native(lib, field), expected)
            try:
                native(lib, field, [0, 2, 2, 5])
            except ValueError:
                pass
            else:
                raise AssertionError('Out-of-range posting accepted')
            check(native(lib, field), expected)
    print('PASS Python + Blood, including malformed range' if lib else 'PASS Python only. Blood skipped.')


if __name__ == '__main__':
    main()
