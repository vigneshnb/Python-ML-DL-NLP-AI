from sklearn.feature_extraction.text import CountVectorizer
from src.data.load_data import load_data

import joblib
 
df = load_data("data/processed/cleaned_emails.csv")
df["clean_email"] = df["clean_email"].fillna("")
 
vectorizer = CountVectorizer(max_features=5000, ngram_range=(1, 2))
 
X = vectorizer.fit_transform(df["clean_email"])

joblib.dump(vectorizer, "models/count_vectorizer.pkl")
 
print(X.shape)

