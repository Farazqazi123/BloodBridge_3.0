"""Start the local application. Stop version 1.0 first if it uses the same port."""
import os
import uvicorn
from bloodbridge.api import app
if __name__ == '__main__':
    uvicorn.run(app, host='127.0.0.1', port=int(os.getenv('PORT','8000')))
