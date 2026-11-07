from collections import Counter

texts = [
    "AI helps enterprise productivity",
    "AI helps developers build applications",
    "Enterprise AI needs reliable data",
]

words = " ".join(texts).lower().split()

print(Counter[str](words))