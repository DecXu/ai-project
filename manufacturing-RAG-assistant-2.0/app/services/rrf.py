from collections import defaultdict


def reciprocal_rank_fusion(
    result_lists,
    k=60,
    top_n=10
):

    scores = defaultdict(float)
    documents = {}

    for result_list in result_lists:

        for rank, item in enumerate(
            result_list,
            start=1
        ):

            doc_id = item["chunk_id"]

            scores[doc_id] += (
                1.0 / (k + rank)
            )

            documents[doc_id] = item

    ranked_ids = sorted(
        scores,
        key=scores.get,
        reverse=True
    )

    results = []

    for doc_id in ranked_ids[:top_n]:

        item = documents[doc_id].copy()

        item["rrf_score"] = scores[doc_id]

        results.append(item)

    return results