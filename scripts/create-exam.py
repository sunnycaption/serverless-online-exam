#!/usr/bin/env python3
"""Create an exam from a JSON file and open it to students.

  export API_BASE_URL=...              # or --base-url
  export ADMIN_REGISTRATION_CODE=...   # from SSM, see docs/deployment-guide.md
  python3 scripts/create-exam.py scripts/sample-exam.json

The file holds the fields of POST /exams plus "questions", as in the sample.
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "load-tests"))
import seed_users  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("file")
    parser.add_argument("--base-url", default=os.environ.get("API_BASE_URL", ""))
    parser.add_argument("--close-others", action="store_true",
                        help="Close every other open exam, so students see only this one.")
    args = parser.parse_args()
    code = os.environ.get("ADMIN_REGISTRATION_CODE", "")
    if not args.base_url or not code:
        sys.exit("set API_BASE_URL and ADMIN_REGISTRATION_CODE first, see --help")

    with open(args.file, encoding="utf-8") as handle:
        exam = json.load(handle)
    session = seed_users.admin_session(args.base_url, code)
    exam_id = seed_users.publish_exam(session, args.base_url, exam)
    print("Open to students: %s, %d questions, %s"
          % (exam_id, len(exam["questions"]), exam["title"]))

    if args.close_others:
        # shortcut: sees the 100 newest open exams, page through them if there are ever more.
        listed = seed_users.expect(200, "list the exams", seed_users.when_free(
            session.get, seed_users.api(args.base_url, "/exams?limit=100")))
        others = [e["examId"] for e in listed["exams"] if e["examId"] != exam_id]
        for other in others:
            seed_users.set_status(session, args.base_url, other, "closed")
        print("Closed %d other exam(s)" % len(others))


if __name__ == "__main__":
    main()
