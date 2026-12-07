from pathlib import Path
import hashlib,json,sqlite3
import argparse
R=Path(__file__).resolve().parents[1]
parser=argparse.ArgumentParser(description='Derive exam membership from the bundled MIT ECDICT tags')
parser.add_argument('--source',type=Path,default=R/'assets/offline_dict.db')
parser.add_argument('--out',type=Path,default=R/'assets/exam_wordbooks.json')
args=parser.parse_args()
c=sqlite3.connect('file:'+ args.source.as_posix()+'?mode=ro',uri=True)
books={'cet4':{'label':'四级','tag':'cet4'},'cet6':{'label':'六级','tag':'cet6'},'kaoyan':{'label':'考研','tag':'ky'}}
words={}
for word,tags in c.execute("SELECT word,tag FROM dict WHERE tag != '' ORDER BY word COLLATE NOCASE"):
 matches=[k for k,v in books.items() if v['tag'] in tags.split()]
 if matches:words[word.casefold()]=matches
forms={form.casefold():word.casefold() for form,word in c.execute('SELECT form,word FROM forms ORDER BY form') if word.casefold() in words and form.casefold() not in words}
for key,book in books.items():book['count']=sum(key in tags for tags in words.values())
with args.source.open('rb') as f:digest=hashlib.file_digest(f,'sha256').hexdigest()
data=dict(schema_version=1,source={'name':'ECDICT 1.0.28','url':'https://github.com/skywind3000/ECDICT','license':'MIT','offline_sha256':digest,'note':'基于内置词典考试标签整理，未命中不代表不在考试范围内'},books=books,words=words,forms=forms)
args.out.write_text(json.dumps(data,ensure_ascii=False,separators=(',',':'),sort_keys=True)+'\n',encoding='utf-8',newline='\n')
print({k:v['count'] for k,v in books.items()},'forms',len(forms),'bytes',args.out.stat().st_size)
