import pandas as pd
import glob

def load_data(folderpath):
    
    files = glob.glob(f"{folderpath}/inshort_news_data-*.csv")
    
    frames = [pd.read_csv(file) for file in files]
    
    df = pd.concat(frames, ignore_index=True)
    print(df.shape)
    print(df.columns)
    return df