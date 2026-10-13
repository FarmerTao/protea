"""Publish identical bytes atomically; bounded filesystem-only retries."""
import builtins,io,os,time,errno,fcntl,uuid
from pathlib import Path
OPEN=builtins.open;IOOPEN=io.open
ROOT=None
class PersistenceError(OSError):pass
RETRY=(0,.1,.2,.4,.8,1.6,3.2)

def publish(path,data):
 p=Path(path);last=None
 for delay in RETRY:
  if delay:time.sleep(delay)
  tmp=p.with_name('.'+p.name+'.pending-'+uuid.uuid4().hex)
  try:
   with OPEN(tmp,'xb') as f:f.write(data);f.flush();os.fsync(f.fileno())
   with OPEN(tmp,'rb') as f:
    if f.read()!=data:raise OSError(errno.EIO,'write readback mismatch')
   os.replace(tmp,p)
   fd=os.open(p.parent,os.O_RDONLY)
   try:os.fsync(fd)
   finally:os.close(fd)
   with OPEN(p,'rb') as f:
    if f.read()!=data:raise OSError(errno.EIO,'published readback mismatch')
   return
  except OSError as e:
   last=e
   if e.errno not in (errno.EIO,errno.ESTALE,errno.ETIMEDOUT,errno.EINTR):raise
  finally:
   try:os.unlink(tmp)
   except FileNotFoundError:pass
   except OSError:pass
 raise PersistenceError(last.errno,str(last))

class Buffered:
 def __init__(self,path,mode,encoding=None,errors=None,newline=None):
  self.name=os.fspath(path);self.mode=mode;self.lock=OPEN(self.name+'.write-lock','a+b');fcntl.flock(self.lock,fcntl.LOCK_EX)
  self.closed=False;self.exclusive='x' in mode
  if self.exclusive and os.path.exists(self.name):self.lock.close();raise FileExistsError(self.name)
  data=b''
  if ('a' in mode or '+' in mode) and os.path.exists(self.name):
   with OPEN(self.name,'rb') as f:data=f.read()
  self.raw=io.BytesIO(data)
  self.buffer=self.raw if 'b' in mode else io.TextIOWrapper(self.raw,encoding=encoding or 'utf-8',errors=errors,newline=newline)
  if 'a' in mode:self.buffer.seek(0,2)
 def __del__(self):
  if self.__dict__.get('buffer') is not None and not self.__dict__.get('closed',True):
   try:self.close()
   except Exception:pass # Native caller subsequently checks required output existence/parse.
 def fileno(self):
  if not self.__dict__.get('native_tmp'):
   self.buffer.flush();data=self.raw.getvalue();position=self.buffer.tell()
   self.native_tmp=self.name+'.pending-fd-'+uuid.uuid4().hex
   raw=OPEN(self.native_tmp,'x+b');raw.write(data);raw.flush();raw.seek(position)
   self.buffer.close();self.raw=None
   self.buffer=raw if 'b' in self.mode else io.TextIOWrapper(raw,encoding='utf-8')
  return self.buffer.fileno()
 def write(self,value):return self.buffer.write(value)
 def writelines(self,value):return self.buffer.writelines(value)
 def read(self,*args):return self.buffer.read(*args)
 def readinto(self,*args):return self.buffer.readinto(*args)
 def readline(self,*args):return self.buffer.readline(*args)
 def readlines(self,*args):return self.buffer.readlines(*args)
 def seek(self,*args):return self.buffer.seek(*args)
 def tell(self):return self.buffer.tell()
 def flush(self):return self.buffer.flush()
 def truncate(self,*args):return self.buffer.truncate(*args)
 def __getattr__(self,k):return getattr(self.buffer,k)
 def __enter__(self):return self
 def __exit__(self,typ,value,tb):
  self.close(commit=typ is None)
 def close(self,commit=True):
  if self.closed:return
  try:
   self.buffer.flush()
   if commit:
    if self.__dict__.get('native_tmp'):
     with OPEN(self.native_tmp,'rb') as f:data=f.read()
    else:data=self.raw.getvalue()
    publish(self.name,data)
  finally:
   self.closed=True;self.buffer.close();self.lock.close()
   if self.__dict__.get('native_tmp'):
    try:os.unlink(self.native_tmp)
    except OSError:pass

def patched(file,mode='r',buffering=-1,encoding=None,errors=None,newline=None,closefd=True,opener=None):
 if opener is not None:return OPEN(file,mode,buffering,encoding,errors,newline,closefd,opener)
 if ROOT and isinstance(file,(str,bytes,os.PathLike)) and os.fsdecode(file).startswith(ROOT+'/') and any(c in mode for c in 'wax+') and not str(file).endswith(('.write-lock','.lock','.log')):
  try:return Buffered(file,mode,encoding,errors,newline)
  except OSError as exc:
   if isinstance(exc,FileExistsError):raise
   raise PersistenceError(exc.errno,str(exc)) from exc
 return OPEN(file,mode,buffering,encoding,errors,newline,closefd,opener)

def install(root):
 global ROOT
 ROOT=str(Path(root).absolute());builtins.open=patched;io.open=patched

def append(path,obj):
 import json
 with Path(path).open('a') as f:f.write(json.dumps(obj,ensure_ascii=False,allow_nan=False)+'\n')
