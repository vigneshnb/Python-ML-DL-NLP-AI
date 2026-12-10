# from src.data.load_data import load_data

# df = load_data('data/raw').

# from src.data.preprocess import clean_text

# cleaned_text = clean_text("""DeepMind's AI system 'AlphaFold' has been recognised as a solution to "protein folding", a grand challenge in biology for over 50 years. DeepMind showed it can predict how proteins fold into 3D shapes, a complex process that is fundamental to understanding the biological machinery of life. AlphaFold can predict the shape of proteins within the width of an atom.""")
# print(cleaned_text)

from src.data.process_dataset import process_dataset

process_dataset()