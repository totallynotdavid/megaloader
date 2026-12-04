# Sample media

Small image and video files for trying Megaloader on files of different formats.
They are uploaded to the file hosts, and `uploads.json` holds the links. The
plugin tests read their fixture URLs from it. `mise run fixtures:ping` checks
that every link still serves these files, and `mise run fixtures:upload`
publishes them again; see `scripts/readme.md`.

## Images

`images/sample-image-01.jpg` to `sample-image-06.jpg`, from
[yavuzceliker/sample-images](https://github.com/yavuzceliker/sample-images)
under the Pixabay Content License.

## Videos

| File                                | Size   | Source                                         |
| ----------------------------------- | ------ | ---------------------------------------------- |
| `videos/sample-video-bunny.webm`    | 5 MB   | [file-examples.com](https://file-examples.com) |
| `videos/sample-video-planet.mov`    | 2 MB   | [file-examples.com](https://file-examples.com) |
| `videos/sample-video-jellyfish.mkv` | 5 MB   | [test-videos.co.uk](https://test-videos.co.uk) |
| `videos/sample-video-rick.mp4`      | 1.5 MB | Custom sample                                  |
