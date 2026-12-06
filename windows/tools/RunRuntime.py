"""Start preparation under the same Windows process-tree policy as sessions."""
import sys

import windows_play
import winjob

if __name__ == "__main__":
    if sys.argv[1:2] == ["setup"]:
        job = winjob.Job()
        job.add_current()
    windows_play.main()
