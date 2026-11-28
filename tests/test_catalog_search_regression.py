import itertools
import unittest
from search_util import Index, edit_distance


class CatalogSearchRegression(unittest.TestCase):
    def test_distance_matches_reference(self):
        def reference(a, b):
            table = [[i + j for j in range(len(b) + 1)] for i in range(len(a) + 1)]
            for i, ca in enumerate(a, 1):
                for j, cb in enumerate(b, 1):
                    table[i][j] = min(table[i - 1][j] + 1, table[i][j - 1] + 1,
                                      table[i - 1][j - 1] + (ca != cb))
                    if i > 1 and j > 1 and ca == b[j - 2] and cb == a[i - 2]:
                        table[i][j] = min(table[i][j], table[i - 2][j - 2] + 1)
            return table[-1][-1]

        words = [''.join(word) for n in range(5) for word in itertools.product('ab', repeat=n)]
        for a, b in itertools.product(words, repeat=2):
            expected = reference(a, b)
            for limit in range(3):
                self.assertEqual(edit_distance(a, b, limit), min(expected, limit + 1), (a, b, limit))

    def test_ranked_results_preserve_stable_ties(self):
        index = Index([(i, 'Panadol tabs', 'بانادول', '', '') for i in range(50, 0, -1)])
        self.assertEqual(index.search('p', limit=3), [50, 49, 48])
        self.assertEqual(index.search('panadoll', limit=3), [50, 49, 48])

    def test_bilingual_normalization(self):
        index = Index([(1, 'Líght Vel', 'لَايْت فِل ٥٠', 'Vitamin C', 'Acme')])
        for query in ('lightvel', 'lihgt vel', 'لايتفل 50', 'vitaminc', 'acme'):
            self.assertEqual(index.search(query), [1], query)
