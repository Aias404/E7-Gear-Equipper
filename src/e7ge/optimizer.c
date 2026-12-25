/* The inner loop of optimizer.py: picks one item per slot, slot by slot, and drops a pick as soon as the best
   of the slots still open can't bring its sums to what a wanted build needs. packaging/native.py compiles it;
   without it optimizer.py does the same with numpy, slower. */

#include <string.h>

#ifdef _WIN32
#define API __declspec(dllexport)
#else
#define API
#endif
#define SLOTS 6
#define WIDTH 40 /* most columns: 8 stats and the build score, a minimum per rating (13), a band (2), a maximum per
                    stat and for the build score (9), the swaps, the weighted sum */

typedef void (*found_fn)(int count, const int *picks, const int *pair);

/* items[slot]: rows of `width` columns, every list in it sorted by the last column, highest first.
   lists: per job and slot (first row, rows). extra: per pair of groups, what its sets add.
   need: what each column has to reach; `found` raises the last one while this runs. Only every `parts`-th item of the
   first slot, from `part` on, is tried, so that threads share the work. */
API void search(const float *const items[SLOTS], int width, int jobs, const int *lists, const int *pair,
                const float *extra, const volatile float *need, const volatile int *stop, int part, int parts,
                int *picks, int *picked_pair, int room, found_fn found)
{
    int count = 0;
    for (int job = 0; job < jobs; job++, lists += 2 * SLOTS) {
        const float *row[SLOTS];
        float rest[SLOTS + 1][WIDTH], sum[SLOTS + 1][WIDTH], goal[WIDTH];
        int at[SLOTS], slot = 0, bad = 0;

        for (int k = 0; k < width; k++) {
            rest[SLOTS][k] = extra[pair[job] * width + k];
            sum[0][k] = 0;
            goal[k] = need[k];
        }
        for (int s = SLOTS - 1; s >= 0; s--) { /* the most the slots from s on can add */
            row[s] = items[s] + (size_t)lists[2 * s] * width;
            for (int k = 0; k < width; k++) {
                float most = row[s][k];
                for (int i = 1; i < lists[2 * s + 1]; i++)
                    if (row[s][i * width + k] > most) most = row[s][i * width + k];
                rest[s][k] = rest[s + 1][k] + most;
            }
        }
        for (int k = 0; k < width; k++) bad |= rest[0][k] < goal[k];
        if (bad) continue;

        at[0] = part - parts;
        while (slot >= 0) {
            at[slot] += slot ? 1 : parts;
            if (at[slot] >= lists[2 * slot + 1]) { slot--; continue; }
            if (slot < 3 && *stop) goto end;
            goal[width - 1] = need[width - 1]; /* the only one that rises */
            const float *item = row[slot] + (size_t)at[slot] * width, *have = sum[slot], *open = rest[slot + 1];
            float *next = sum[slot + 1];
            /* sorted: the items after this one reach even less */
            if (have[width - 1] + item[width - 1] + open[width - 1] < goal[width - 1]) { slot--; continue; }
            bad = 0;
            for (int k = 0; k < width; k++) {
                next[k] = have[k] + item[k];
                bad |= next[k] + open[k] < goal[k];
            }
            if (bad) continue;
            if (slot < SLOTS - 1) { at[++slot] = -1; continue; }
            for (int s = 0; s < SLOTS; s++) picks[count * SLOTS + s] = lists[2 * s] + at[s];
            picked_pair[count] = pair[job];
            if (++count == room) { found(count, picks, picked_pair); count = 0; }
        }
    }
end:
    if (count) found(count, picks, picked_pair);
}
